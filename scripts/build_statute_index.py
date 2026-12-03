from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

# Allow running as `python scripts/build_statute_index.py` from repo root
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.tools.evidence_extractor import detect_bot_block, detect_spa_shell  # noqa: E402
from backend.app.tools.fetcher import safe_fetcher  # noqa: E402
from backend.app.tools.html_parser import HTMLParser  # noqa: E402
from backend.app.tools.pdf_parser import PDFParser  # noqa: E402

logger = logging.getLogger(__name__)


def extract_section_text(full_text: str, section_or_rule: str) -> str:
    """Extracts the block corresponding to section_or_rule when a page contains multiple sections."""
    clean = (full_text or "").strip()
    if not clean:
        return ""

    target = (section_or_rule or "").strip()
    m_target = re.match(r"^(Section|Rule)\s+(\d+[A-Za-z]?)", target, re.IGNORECASE)
    if not m_target:
        return clean

    kind = m_target.group(1)
    num = m_target.group(2)
    heading_re = re.compile(rf"(?im)^(?:#+\s*)?{kind}\s+{re.escape(num)}\b")
    match = heading_re.search(clean)
    if not match:
        return clean

    start = match.start()
    next_heading_re = re.compile(
        rf"(?im)^(?:#+\s*)?{kind}\s+(?!{re.escape(num)}\b)\d+[A-Za-z]?\b"
    )
    next_match = next_heading_re.search(clean, pos=match.end())
    if next_match:
        return clean[start : next_match.start()].strip()
    return clean[start:].strip()


async def build_statute_index(
    seed_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    """Fetches allowlisted seed URLs and writes data/statute_index.json without fabricating missing entries."""
    seed_data = yaml.safe_load(seed_path.read_text(encoding="utf-8")) or {}
    raw_entries = seed_data.get("entries") or []

    indexed_entries: list[dict[str, Any]] = []
    missing_entries: list[dict[str, Any]] = []

    for item in raw_entries:
        act = str(item.get("act") or "").strip()
        section_or_rule = str(item.get("section_or_rule") or "").strip()
        url = str(item.get("url") or "").strip()

        if not url:
            missing_entries.append({
                "act": act,
                "section_or_rule": section_or_rule,
                "url": "",
                "reason": "missing_url",
            })
            continue

        try:
            doc = await safe_fetcher.fetch(url, allow_unverified=False)
            if "pdf" in doc.content_type or doc.url.lower().endswith(".pdf"):
                parsed = PDFParser.parse_pdf_bytes(doc.content)
            else:
                html_str = doc.content.decode("utf-8", errors="replace")
                parsed = HTMLParser.parse_html(html_str, base_url=doc.url)
                raw_text = parsed.get("text") or ""
                if detect_bot_block(html_str, raw_text):
                    raise RuntimeError("Bot/WAF interstitial detected")
                if detect_spa_shell(html_str, raw_text):
                    rendered = await safe_fetcher.fetch_rendered_html(doc.url)
                    if rendered is not None:
                        rendered_html = rendered.content.decode("utf-8", errors="replace")
                        parsed = HTMLParser.parse_html(rendered_html, base_url=doc.url)

            extracted_text = extract_section_text(parsed.get("text") or "", section_or_rule)
            if not extracted_text:
                raise RuntimeError("Parsed page yielded empty text")

            sha256 = hashlib.sha256(extracted_text.encode("utf-8")).hexdigest()
            indexed_entries.append({
                "act": act,
                "section_or_rule": section_or_rule,
                "text": extracted_text,
                "source_url": doc.url,
                "fetched_at": datetime.now(UTC).isoformat(),
                "sha256": sha256,
            })
        except Exception as exc:
            logger.warning(f"Failed indexing {act} {section_or_rule} ({url}): {exc}")
            missing_entries.append({
                "act": act,
                "section_or_rule": section_or_rule,
                "url": url,
                "reason": f"{type(exc).__name__}: {exc}",
            })

    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "entries": indexed_entries,
        "missing": missing_entries,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build local GST statute index from allowlisted seed URLs.")
    parser.add_argument("--seed", type=Path, default=_REPO_ROOT / "config" / "statute_seed.yaml")
    parser.add_argument("--output", type=Path, default=_REPO_ROOT / "data" / "statute_index.json")
    args = parser.parse_args()

    result = asyncio.run(build_statute_index(args.seed, args.output))
    print(
        f"Built statute index: {len(result['entries'])} indexed, "
        f"{len(result['missing'])} missing -> {args.output}"
    )


if __name__ == "__main__":
    main()
