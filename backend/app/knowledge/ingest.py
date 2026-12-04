from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from backend.app.knowledge.store import KnowledgeStore, normalize_citation_key, normalize_transaction_date
from backend.app.tools.evidence_extractor import detect_spa_shell
from backend.app.tools.fetcher import safe_fetcher
from backend.app.tools.html_parser import HTMLParser
from backend.app.tools.pdf_parser import PDFParser

logger = logging.getLogger(__name__)

_COMMENCEMENT_RE = re.compile(
    r"(?:shall\s+come\s+into\s+force\s+(?:on\s+and\s+from|with\s+effect\s+from|on\s+the|on)|"
    r"effective\s+(?:from|w\.?e\.?f\.?)|w\.?e\.?f\.?)\s*"
    r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+20\d{2}|20\d{2}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]20\d{2})",
    re.IGNORECASE,
)

_PORTAL_CHROME_UI_MARKERS = (
    "amendment history is shown only for certain notifications",
    "number\ndate\ncategory\nfile size\ndownload",
    "ad hoc exemption order",
    "cbic – home",
)


def is_portal_table_chrome(text: str) -> bool:
    """Detects interactive portal search/navigation UI chrome lacking real statutory text."""
    body_l = (text or "").strip().lower()
    if not body_l or len(body_l) < 150:
        return True
    if any(marker in body_l for marker in _PORTAL_CHROME_UI_MARKERS) and len(body_l) < 3500:
        return True
    return False

_LEGAL_UNIT_BOUNDARY_RE = re.compile(
    r"(?m)^(?=(?:Section|Rule)\s+\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*|\(\d+[a-zA-Z]?\)|"
    r"Provided\s+(?:also\s+|further\s+)?that\b|Explanation\s*\d*\s*[:.—-])"
)


def parse_explicit_effective_date(text: str) -> str:
    """Extracts explicit commencement date from legal text; returns 'unknown' instead of guessing."""
    match = _COMMENCEMENT_RE.search(text or "")
    if not match:
        return "unknown"
    raw = match.group(1).strip()
    dmy_slash = re.match(r"^(\d{2})[-/](\d{2})[-/](20\d{2})$", raw)
    if dmy_slash:
        return f"{dmy_slash.group(3)}-{dmy_slash.group(2)}-{dmy_slash.group(1)}"
    return normalize_transaction_date(raw) or "unknown"


def split_legal_text_into_units(
    text: str,
    document_id: str,
    act_or_instrument: str,
    effective_from: str = "unknown",
    effective_to: str | None = None,
    category: str = "general",
    base_citation: str = "",
) -> list[dict[str, Any]]:
    """Splits legal text along Section / Sub-section / Proviso / Explanation boundaries instead of character windows."""
    clean = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if not clean:
        return []

    raw_blocks = [b.strip() for b in _LEGAL_UNIT_BOUNDARY_RE.split(clean) if b and b.strip()]
    if not raw_blocks:
        raw_blocks = [clean]

    units: list[dict[str, Any]] = []
    current_parent_id: str | None = None
    current_base_cit = normalize_citation_key(base_citation) or "general provision"

    for idx, block in enumerate(raw_blocks):
        lower = block.lower()
        if lower.startswith("provided "):
            unit_type = "proviso"
            cit_key = f"{current_base_cit} proviso"
            cit_disp = f"Proviso to {base_citation or act_or_instrument}"
            parent_id = current_parent_id
        elif lower.startswith("explanation"):
            unit_type = "explanation"
            cit_key = f"{current_base_cit} explanation"
            cit_disp = f"Explanation to {base_citation or act_or_instrument}"
            parent_id = current_parent_id
        else:
            head_match = re.match(r"^((?:Section|Rule)\s+\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)", block, re.IGNORECASE)
            if head_match:
                cit_disp = f"{head_match.group(1)} ({act_or_instrument})"
                cit_key = normalize_citation_key(head_match.group(1))
                current_base_cit = cit_key
                unit_type = "rule" if cit_key.startswith("rule") else "section"
                parent_id = None
            elif re.match(r"^\(\d+[a-zA-Z]?\)", block):
                sub = re.match(r"^(\(\d+[a-zA-Z]?\))", block).group(1)  # type: ignore[union-attr]
                base_root = re.sub(r"\(\d+.*", "", current_base_cit).strip()
                cit_key = f"{base_root}{sub}".strip()
                cit_disp = f"{cit_key.title()} ({act_or_instrument})"
                unit_type = "subsection"
                parent_id = None
            else:
                cit_key = current_base_cit
                cit_disp = base_citation or act_or_instrument
                unit_type = "para"
                parent_id = None

        unit_id = f"{document_id}-u{idx:03d}"
        if unit_type in ("section", "subsection", "rule"):
            current_parent_id = unit_id

        units.append({
            "unit_id": unit_id,
            "document_id": document_id,
            "parent_unit_id": parent_id,
            "unit_type": unit_type,
            "citation_key": cit_key,
            "citation_display": cit_disp,
            "act_or_instrument": act_or_instrument,
            "heading": block.splitlines()[0][:160],
            "category": category,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "status": "in_force" if effective_to is None else "amended",
            "sort_order": idx + 1,
            "body_text": block,
        })

    return units


async def ingest_manifest(
    manifest_path: str | Path,
    store: KnowledgeStore,
    allow_unverified: bool = False,
    playwright_timeout_ms: int = 40000,
    raw_archive_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Fetches/reads documents defined in a category manifest.yaml and loads them into SQLite + FTS5."""
    data = yaml.safe_load(Path(manifest_path).read_text(encoding="utf-8")) or {}
    category = data.get("category", "general")
    entries = data.get("sources") or []
    summary = {
        "category": category,
        "processed": 0,
        "ingested": 0,
        "curated_seed": 0,
        "unchanged": 0,
        "failed": 0,
        "needs_review": 0,
    }
    now_iso = datetime.now(timezone.utc).isoformat()
    archive_root = Path(raw_archive_dir) / category if raw_archive_dir else None
    if archive_root is not None:
        archive_root.mkdir(parents=True, exist_ok=True)

    for entry in entries:
        summary["processed"] += 1
        doc_id = entry["document_id"]
        url = entry.get("source_url") or ""
        local_path_raw = entry.get("local_path")

        if entry.get("use_curated_seed") and not local_path_raw:
            summary["curated_seed"] += 1
            store.log_ingestion(
                document_id=doc_id,
                source_url=url,
                content_hash="curated-seed",
                units_created=0,
                status="curated_seed",
                detail="Backed by verified curated seed units; awaiting direct PDF/local_path replacement.",
                logged_at=now_iso,
            )
            continue

        try:
            parsed: dict[str, Any] = {}
            if local_path_raw:
                local_file = Path(local_path_raw)
                raw_bytes = local_file.read_bytes()
                if local_file.suffix.lower() == ".pdf":
                    parsed = PDFParser.parse_pdf_bytes(raw_bytes)
                    text = parsed.get("text") or ""
                elif local_file.suffix.lower() in (".html", ".htm"):
                    html = raw_bytes.decode("utf-8", errors="replace")
                    parsed = HTMLParser.parse_html(html, base_url=url or str(local_file))
                    text = parsed.get("text") or ""
                else:
                    text = raw_bytes.decode("utf-8", errors="replace")
            else:
                fetched = await safe_fetcher.fetch(url, allow_unverified=allow_unverified)
                is_pdf = "pdf" in (fetched.content_type or "").lower() or url.lower().endswith(".pdf") or "/view-pdf/" in url.lower()
                if is_pdf:
                    parsed = PDFParser.parse_pdf_bytes(fetched.content)
                    text = parsed.get("text") or ""
                    if archive_root is not None and len(text.strip()) >= 150:
                        (archive_root / f"{doc_id}.pdf").write_bytes(fetched.content)
                else:
                    html = fetched.content.decode("utf-8", errors="replace")
                    parsed = HTMLParser.parse_html(html, base_url=url)
                    text = parsed.get("text") or ""
                    if detect_spa_shell(html, text):
                        rendered = await safe_fetcher.fetch_rendered_html(url, timeout_ms=playwright_timeout_ms)
                        if rendered is not None:
                            html = rendered.content.decode("utf-8", errors="replace")
                            parsed = HTMLParser.parse_html(html, base_url=url)
                            text = parsed.get("text") or ""
                    if archive_root is not None and not is_portal_table_chrome(text):
                        (archive_root / f"{doc_id}.html").write_text(html, encoding="utf-8")

            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            eff_from = entry.get("effective_from") or parse_explicit_effective_date(text)
            if is_portal_table_chrome(text):
                summary["needs_review"] += 1
                store.log_ingestion(
                    document_id=doc_id,
                    source_url=url,
                    content_hash=content_hash,
                    units_created=0,
                    status="needs_review",
                    detail="Rejected portal UI chrome / SPA search table lacking primary statutory text; preserved existing units.",
                    logged_at=now_iso,
                )
                continue

            needs_review = eff_from == "unknown"

            store.upsert_document({
                "document_id": doc_id,
                "document_type": entry.get("document_type", "NOTIFICATION"),
                "document_number": entry.get("document_number", ""),
                "title": entry.get("title") or parsed.get("title") or doc_id,
                "authority": entry.get("authority", "CBIC"),
                "jurisdiction": entry.get("jurisdiction", "Central"),
                "category": category,
                "issue_date": entry.get("issue_date"),
                "effective_from": eff_from,
                "effective_to": entry.get("effective_to"),
                "status": entry.get("status", "in_force"),
                "source_url": url,
                "retrieved_at": now_iso,
                "content_hash": content_hash,
                "needs_review": needs_review,
            })

            units = split_legal_text_into_units(
                text=text,
                document_id=doc_id,
                act_or_instrument=entry.get("document_number") or entry.get("title") or doc_id,
                effective_from=eff_from,
                effective_to=entry.get("effective_to"),
                category=category,
                base_citation=entry.get("base_citation", ""),
            )
            for u in units:
                store.upsert_legal_unit(u)

            status_flag = "needs_review" if needs_review else "ingested"
            if needs_review:
                summary["needs_review"] += 1
            else:
                summary["ingested"] += 1

            store.log_ingestion(
                document_id=doc_id,
                source_url=url,
                content_hash=content_hash,
                units_created=len(units),
                status=status_flag,
                logged_at=now_iso,
            )
        except Exception as exc:
            summary["failed"] += 1
            logger.warning(f"Manifest ingestion failed for {doc_id} ({url}): {exc}")
            store.log_ingestion(
                document_id=doc_id,
                source_url=url,
                content_hash="",
                units_created=0,
                status="failed",
                detail=str(exc),
                logged_at=now_iso,
            )

    return summary
