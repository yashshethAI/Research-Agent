from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.knowledge.coverage import coverage_auditor, load_gst_manifest  # noqa: E402
from backend.app.knowledge.db import knowledge_db  # noqa: E402
from backend.app.knowledge.sync_pipeline import sync_pipeline  # noqa: E402


def _default_seed_urls() -> list[tuple[str, str | None]]:
    manifest = load_gst_manifest()
    seeds = manifest.get("official_seed_directories") or []
    if seeds:
        return [(s["url"], s.get("doc_type")) for s in seeds if s.get("url")]
    return [
        ("https://taxinformation.cbic.gov.in/", "bare_act"),
        ("https://www.cbic.gov.in/", "amending_notification"),
        ("https://gstcouncil.gov.in/gst-council-meetings", "circular"),
        ("https://gstat.gov.in/", "case_law"),
    ]


async def _run(args: argparse.Namespace) -> int:
    if args.init_schema:
        await knowledge_db.open()
        ok, msg = await knowledge_db.health_check()
        print(f"Schema init: ok={ok} ({msg})")
        if not args.url and not args.seed_file and not args.use_defaults and not args.crawl and not args.audit_coverage:
            await knowledge_db.close()
            return 0 if ok else 1

    if args.audit_coverage:
        await knowledge_db.open()
        report = await coverage_auditor.audit()
        await knowledge_db.close()
        print(json.dumps(report, indent=2))
        return 0

    targets: list[tuple[str, str | None]] = []
    if args.retry_errors:
        await knowledge_db.open()
        targets.extend(await sync_pipeline.get_retryable_error_urls())

    for u in args.url or []:
        targets.append((u, args.doc_type))

    if args.seed_file:
        seed_path = Path(args.seed_file)
        for line in seed_path.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if clean and not clean.startswith("#"):
                targets.append((clean, args.doc_type))

    if args.use_defaults or (not targets and not args.retry_errors):
        targets.extend(_default_seed_urls())

    if args.limit and args.limit > 0:
        targets = targets[: args.limit]

    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "crawl": args.crawl,
                    "max_depth": args.max_depth,
                    "max_pages": args.max_pages,
                    "targets": [{"url": u, "doc_type": dt} for u, dt in targets],
                },
                indent=2,
            )
        )
        return 0

    await knowledge_db.open()
    if args.crawl:
        def _on_progress(done: int, total: int, q_len: int, res: dict) -> None:
            st = res.get("status", "unknown")
            u = res.get("url", "")
            extra = ""
            if "chunks" in res:
                extra = f" (chunks={res['chunks']}, embedded={res.get('embedded', False)})"
            elif res.get("error"):
                extra = f" ({res['error']})"
            print(f"[{done}/{total}] [{st}] {u}{extra} | queue={q_len}", flush=True)

        summary = await sync_pipeline.crawl_official_sources(
            seed_urls=targets,
            max_depth=args.max_depth,
            max_pages=args.max_pages,
            skip_existing=not args.refresh,
            progress_callback=_on_progress,
        )
        await knowledge_db.close()
        print(json.dumps(summary, indent=2))
        return 0

    results = []
    for url, doc_type in targets:
        try:
            res = await sync_pipeline.sync_url(url, doc_type_hint=doc_type, discover_links=False)
            results.append(res)
            print(f"[OK] {url} -> {res.get('status')} (chunks={res.get('chunks', 0)})")
        except Exception as exc:
            results.append({"status": "error", "url": url, "error": str(exc)})
            print(f"[ERR] {url} -> {exc}")

    await knowledge_db.close()
    print(json.dumps({"synced": len(results), "results": results}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Incremental Official GST Crawler & Corpus Sync into PostgreSQL + pgvector")
    parser.add_argument("--init-schema", action="store_true", help="Ensure pgvector extensions & tables exist")
    parser.add_argument("--crawl", action="store_true", help="Recursively crawl links inside official seed portals (HTML + PDF + SPA)")
    parser.add_argument("--max-depth", type=int, default=None, help="Maximum BFS crawl depth (defaults to CRAWL_MAX_DEPTH)")
    parser.add_argument("--max-pages", type=int, default=None, help="Maximum pages/PDFs processed per run (defaults to CRAWL_MAX_PAGES_PER_RUN)")
    parser.add_argument("--audit-coverage", action="store_true", help="Audit PostgreSQL corpus against config/gst_manifest.yaml")
    parser.add_argument("--retry-errors", action="store_true", help="Retry previously failed/blocked URLs from crawl_urls")
    parser.add_argument("--refresh", action="store_true", help="Re-crawl URLs already marked ingested/unchanged in crawl_urls")
    parser.add_argument("--url", action="append", help="Specific official URL to fetch and ingest")
    parser.add_argument("--seed-file", help="Path to newline-delimited seed URLs file")
    parser.add_argument("--doc-type", help="Optional archetype hint: bare_act|rate_notification|amending_notification|circular|case_law")
    parser.add_argument("--use-defaults", action="store_true", help="Include built-in official seed directories from gst_manifest.yaml")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of seed URLs")
    parser.add_argument("--dry-run", action="store_true", help="Print target URLs without fetching or writing to DB")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
