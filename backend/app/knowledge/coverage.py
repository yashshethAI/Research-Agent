from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from backend.app.knowledge.db import KnowledgeDatabase, knowledge_db

logger = logging.getLogger(__name__)


def load_gst_manifest() -> dict[str, Any]:
    """Loads config/gst_manifest.yaml statutory coverage targets."""
    candidates = [
        Path("config/gst_manifest.yaml"),
        Path(__file__).resolve().parent.parent.parent.parent / "config" / "gst_manifest.yaml",
    ]
    for path in candidates:
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
    return {
        "official_seed_directories": [],
        "core_cgst_sections": [],
        "core_cgst_rules": [],
        "flagship_notifications": [],
    }


class CoverageAuditor:
    """Audits ingested PostgreSQL + pgvector GST coverage against canonical statutory manifest."""

    def __init__(self, db: KnowledgeDatabase | None = None) -> None:
        self.db = db or knowledge_db

    async def audit(self) -> dict[str, Any]:
        manifest = load_gst_manifest()
        sections = [str(s).strip() for s in manifest.get("core_cgst_sections", []) if s]
        rules = [str(r).strip() for r in manifest.get("core_cgst_rules", []) if r]
        notifs = [str(n).strip() for n in manifest.get("flagship_notifications", []) if n]

        ok, msg = await self.db.health_check()
        if not ok:
            return {
                "reachable": False,
                "message": msg,
                "sections": {"expected": len(sections), "covered": [], "missing": sections, "coverage_pct": 0.0},
                "rules": {"expected": len(rules), "covered": [], "missing": rules, "coverage_pct": 0.0},
                "flagship_notifications": {"expected": len(notifs), "covered": [], "missing": notifs, "coverage_pct": 0.0},
                "vectors": {"chunks": 0, "embedded_chunks": 0, "completeness_pct": 0.0},
                "crawl_status": {},
            }

        def _collect(conn) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM legal_chunks) AS chunks,
                        (SELECT COUNT(*) FROM legal_chunks WHERE embedding IS NOT NULL) AS embedded_chunks
                    """
                )
                vec_row = cur.fetchone() or {"chunks": 0, "embedded_chunks": 0}

                cur.execute("SELECT status, COUNT(*) AS cnt FROM crawl_urls GROUP BY status")
                crawl_rows = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}

                cur.execute(
                    """
                    SELECT lower(coalesce(p.section_or_rule, '') || ' ' || coalesce(d.title, '')) AS text_sig
                    FROM legal_parent_units p
                    JOIN legal_documents d ON d.doc_id = p.doc_id
                    WHERE d.is_active = TRUE
                    """
                )
                parent_sigs = [r["text_sig"] for r in cur.fetchall()]

                cur.execute(
                    """
                    SELECT lower(coalesce(notification_no, '') || ' ' || coalesce(title, '') || ' ' || coalesce(url, '')) AS notif_sig
                    FROM legal_documents
                    WHERE is_active = TRUE
                    """
                )
                doc_sigs = [r["notif_sig"] for r in cur.fetchall()]

            return {
                "chunks": int(vec_row.get("chunks") or 0),
                "embedded_chunks": int(vec_row.get("embedded_chunks") or 0),
                "crawl_status": crawl_rows,
                "parent_sigs": parent_sigs,
                "doc_sigs": doc_sigs,
            }

        stats = await self.db.run(_collect)
        parent_blob = "\n".join(stats["parent_sigs"])
        doc_blob = "\n".join(stats["doc_sigs"])

        def _check_items(items: list[str], blob: str) -> dict[str, Any]:
            covered = [item for item in items if item.lower() in blob]
            missing = [item for item in items if item.lower() not in blob]
            pct = round((len(covered) / len(items)) * 100.0, 1) if items else 100.0
            return {
                "expected": len(items),
                "covered_count": len(covered),
                "covered": covered,
                "missing": missing,
                "coverage_pct": pct,
            }

        chunks = stats["chunks"]
        embedded = stats["embedded_chunks"]
        vec_pct = round((embedded / chunks) * 100.0, 1) if chunks else 0.0

        return {
            "reachable": True,
            "message": msg,
            "sections": _check_items(sections, parent_blob),
            "rules": _check_items(rules, parent_blob),
            "flagship_notifications": _check_items(notifs, doc_blob),
            "vectors": {
                "chunks": chunks,
                "embedded_chunks": embedded,
                "completeness_pct": vec_pct,
            },
            "crawl_status": stats["crawl_status"],
        }


coverage_auditor = CoverageAuditor()
