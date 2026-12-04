from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.knowledge.ingest import (  # noqa: E402
    ingest_manifest,
    is_portal_table_chrome,
    parse_explicit_effective_date,
    split_legal_text_into_units,
)
from backend.app.knowledge.store import KnowledgeStore, get_knowledge_store  # noqa: E402
from backend.app.tools.fetcher import safe_fetcher  # noqa: E402
from backend.app.tools.html_parser import HTMLParser  # noqa: E402
from backend.app.tools.pdf_parser import PDFParser  # noqa: E402
from backend.app.tools.search.searxng_adapter import SearXNGSearchAdapter  # noqa: E402
from backend.app.tools.source_validator import source_validator  # noqa: E402

_OFFICIAL_DISCOVERY_DOMAINS = [
    "taxinformation.cbic.gov.in",
    "gstcouncil.gov.in",
    "cbic-gst.gov.in",
    "cbic.gov.in",
    "www.cbic.gov.in",
    "indiacode.nic.in",
]


def is_direct_statutory_url(url: str) -> bool:
    """Returns True for direct official PDFs or statutory bare-act HTML endpoints (avoiding portal landing SPAs)."""
    u_l = (url or "").lower()
    if any(p in u_l for p in ("/content-page/explore-", "cbic-content-mst/notification-")):
        return False
    return (
        u_l.endswith(".pdf")
        or "/view-pdf/" in u_l
        or "/tax_repository/" in u_l
        or "/sites/default/files/" in u_l
    )


async def discover_and_ingest_query(
    query: str,
    store: KnowledgeStore,
    category: str = "general",
    raw_dir: Path = ROOT_DIR / "data" / "corpus_raw",
    max_docs: int = 3,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Discovers official Tier 1 .pdf / bare-act HTML documents via SearXNG and loads them into SQLite + FTS5."""
    adapter = SearXNGSearchAdapter()
    hits = await adapter.search(query=query, domains=_OFFICIAL_DISCOVERY_DOMAINS, max_results=10)

    candidates: list[str] = []
    for hit in hits:
        ok, _ = source_validator.validate_url(hit.url, allow_unverified=False)
        if not ok:
            continue
        host = (urlparse(hit.url).hostname or "").lower()
        if not any(host == d or host.endswith("." + d) for d in _OFFICIAL_DISCOVERY_DOMAINS):
            continue
        if is_direct_statutory_url(hit.url) and hit.url not in candidates:
            candidates.append(hit.url)
        if len(candidates) >= max_docs:
            break

    report: dict[str, Any] = {
        "query": query,
        "category": category,
        "discovered_urls": candidates,
        "ingested": 0,
        "needs_review": 0,
        "failed": 0,
        "details": [],
    }
    if dry_run:
        return report

    cat_dir = raw_dir / category
    cat_dir.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()

    for url in candidates:
        slug = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        doc_id = f"discovered-{category}-{slug}"
        try:
            fetched = await safe_fetcher.fetch(url, allow_unverified=False)
            is_pdf = "pdf" in (fetched.content_type or "").lower() or url.lower().endswith(".pdf") or "/view-pdf/" in url.lower()
            if is_pdf:
                parsed = PDFParser.parse_pdf_bytes(fetched.content)
                text = parsed.get("text") or ""
                ext = "pdf"
            else:
                html = fetched.content.decode("utf-8", errors="replace")
                parsed = HTMLParser.parse_html(html, base_url=url)
                text = parsed.get("text") or ""
                ext = "html"

            if is_portal_table_chrome(text):
                report["needs_review"] += 1
                report["details"].append({"url": url, "status": "skipped_chrome"})
                continue

            raw_file = cat_dir / f"{doc_id}.{ext}"
            raw_file.write_bytes(fetched.content)
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            eff_from = parse_explicit_effective_date(text)
            needs_review = eff_from == "unknown"

            store.upsert_document({
                "document_id": doc_id,
                "document_type": "NOTIFICATION" if "notif" in url.lower() or "pdf" in ext else "ACT",
                "document_number": parsed.get("title") or doc_id,
                "title": parsed.get("title") or query,
                "authority": "CBIC / Official Portal",
                "jurisdiction": "Central",
                "category": category,
                "issue_date": None,
                "effective_from": eff_from,
                "effective_to": None,
                "status": "unknown" if needs_review else "in_force",
                "source_url": url,
                "retrieved_at": now_iso,
                "content_hash": content_hash,
                "needs_review": needs_review,
            })

            units = split_legal_text_into_units(
                text=text,
                document_id=doc_id,
                act_or_instrument=parsed.get("title") or "CBIC Official Source",
                effective_from=eff_from,
                category=category,
                base_citation=query,
            )
            for u in units:
                store.upsert_legal_unit(u)

            store.log_ingestion(
                document_id=doc_id,
                source_url=url,
                content_hash=content_hash,
                units_created=len(units),
                status="needs_review" if needs_review else "ingested",
                logged_at=now_iso,
            )
            if needs_review:
                report["needs_review"] += 1
            else:
                report["ingested"] += 1
            report["details"].append({"url": url, "doc_id": doc_id, "units": len(units), "effective_from": eff_from})
        except Exception as exc:
            report["failed"] += 1
            report["details"].append({"url": url, "status": "failed", "error": f"{type(exc).__name__}: {exc}"})

    return report


def _discover_manifests(category: str | None) -> list[Path]:
    packs_root = ROOT_DIR / "backend" / "app" / "knowledge" / "category_packs"
    if category and category != "all":
        p = packs_root / category / "manifest.yaml"
        if not p.exists():
            raise FileNotFoundError(f"Manifest not found for category '{category}': {p}")
        return [p]
    return sorted(packs_root.glob("*/manifest.yaml"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest verified official CBIC/GST Council legal sources into SQLite Tier 0.")
    parser.add_argument("--category", default="registration", help="Category pack name or 'all'")
    parser.add_argument("--manifest", default=None, help="Explicit manifest.yaml path")
    parser.add_argument("--query", default=None, help="Ad-hoc official query to discover & ingest direct PDFs/HTML via SearXNG")
    parser.add_argument("--raw-dir", default=str(ROOT_DIR / "data" / "corpus_raw"), help="Directory to archive downloaded files")
    parser.add_argument("--max-docs", type=int, default=3, help="Max discovered docs for --query mode")
    parser.add_argument("--dry-run", action="store_true", help="Discover/validate targets without writing to SQLite")
    args = parser.parse_args()

    store = get_knowledge_store()

    async def _run() -> dict[str, Any]:
        if args.query:
            res = await discover_and_ingest_query(
                query=args.query,
                store=store,
                category=args.category if args.category != "all" else "general",
                raw_dir=Path(args.raw_dir),
                max_docs=args.max_docs,
                dry_run=args.dry_run,
            )
            return {"mode": "discover_query", "result": res, "snapshot": store.get_snapshot_info()}

        manifests = [Path(args.manifest)] if args.manifest else _discover_manifests(args.category)
        if args.dry_run:
            return {"mode": "dry_run", "manifests": [str(m) for m in manifests], "snapshot": store.get_snapshot_info()}

        summaries = []
        for mpath in manifests:
            summaries.append(await ingest_manifest(mpath, store, raw_archive_dir=Path(args.raw_dir)))
        return {"mode": "manifest", "summaries": summaries, "snapshot": store.get_snapshot_info()}

    output = asyncio.run(_run())
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
