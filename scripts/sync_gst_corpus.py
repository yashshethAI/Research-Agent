from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.knowledge.db import knowledge_db  # noqa: E402
from backend.app.knowledge.sync_pipeline import sync_pipeline  # noqa: E402

DEFAULT_OFFICIAL_SEED_URLS: list[tuple[str, str]] = [
    ("https://cbic-gst.gov.in/gst-acts.html", "bare_act"),
    ("https://cbic-gst.gov.in/central-tax-notifications.html", "amending_notification"),
    ("https://cbic-gst.gov.in/sectoral-faq.html", "circular"),
    ("https://gstcouncil.gov.in/gst-council-meetings", "circular"),
]


async def _run(args: argparse.Namespace) -> int:
    if args.init_schema:
        await knowledge_db.open()
        ok, msg = await knowledge_db.health_check()
        print(f"Schema init: ok={ok} ({msg})")
        if not args.url and not args.seed_file and not args.use_defaults:
            await knowledge_db.close()
            return 0 if ok else 1

    targets: list[tuple[str, str | None]] = []
    for u in args.url or []:
        targets.append((u, args.doc_type))
    if args.seed_file:
        seed_path = Path(args.seed_file)
        for line in seed_path.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if clean and not clean.startswith("#"):
                targets.append((clean, args.doc_type))
    if args.use_defaults or not targets:
        targets.extend(DEFAULT_OFFICIAL_SEED_URLS)

    if args.limit and args.limit > 0:
        targets = targets[: args.limit]

    if args.dry_run:
        print(json.dumps({"dry_run": True, "targets": [{"url": u, "doc_type": dt} for u, dt in targets]}, indent=2))
        return 0

    await knowledge_db.open()
    results = []
    for url, doc_type in targets:
        try:
            res = await sync_pipeline.sync_url(url, doc_type_hint=doc_type)
            results.append(res)
            print(f"[OK] {url} -> {res.get('status')} (chunks={res.get('chunks', 0)})")
        except Exception as exc:
            results.append({"status": "error", "url": url, "error": str(exc)})
            print(f"[ERR] {url} -> {exc}")

    await knowledge_db.close()
    print(json.dumps({"synced": len(results), "results": results}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Incremental GST Corpus Sync into PostgreSQL + pgvector")
    parser.add_argument("--init-schema", action="store_true", help="Ensure pgvector extensions & tables exist")
    parser.add_argument("--url", action="append", help="Specific official URL to fetch and ingest")
    parser.add_argument("--seed-file", help="Path to newline-delimited seed URLs file")
    parser.add_argument("--doc-type", help="Optional archetype hint: bare_act|rate_notification|amending_notification|circular|case_law")
    parser.add_argument("--use-defaults", action="store_true", help="Include built-in official seed URLs")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of URLs synced")
    parser.add_argument("--dry-run", action="store_true", help="Print target URLs without fetching or writing to DB")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
