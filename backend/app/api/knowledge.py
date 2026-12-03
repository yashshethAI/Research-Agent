from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter

from backend.app.core.config import settings
from backend.app.knowledge.coverage import coverage_auditor
from backend.app.knowledge.db import knowledge_db
from backend.app.knowledge.embeddings import embedding_client
from backend.app.knowledge.legal_graph import legal_graph

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/knowledge", tags=["Knowledge"])


@router.get("/status")
async def knowledge_status() -> dict[str, Any]:
    """Reports local PostgreSQL + pgvector corpus statistics and health."""
    ok, msg = await knowledge_db.health_check()
    counts: dict[str, Any] = {
        "documents": 0,
        "parent_units": 0,
        "chunks": 0,
        "embedded_chunks": 0,
        "provision_links": 0,
        "latest_synced_at": None,
    }
    if ok:
        def _fetch_counts(conn) -> dict[str, Any] | None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM legal_documents) AS documents,
                        (SELECT COUNT(*) FROM legal_parent_units) AS parent_units,
                        (SELECT COUNT(*) FROM legal_chunks) AS chunks,
                        (SELECT COUNT(*) FROM legal_chunks WHERE embedding IS NOT NULL) AS embedded_chunks,
                        (SELECT COUNT(*) FROM provision_links) AS provision_links,
                        (SELECT MAX(synced_at) FROM legal_documents) AS latest_synced_at
                    """
                )
                return cur.fetchone()

        try:
            row = await knowledge_db.run(_fetch_counts)
            if row:
                latest = row.get("latest_synced_at")
                counts = {
                    "documents": int(row.get("documents") or 0),
                    "parent_units": int(row.get("parent_units") or 0),
                    "chunks": int(row.get("chunks") or 0),
                    "embedded_chunks": int(row.get("embedded_chunks") or 0),
                    "provision_links": int(row.get("provision_links") or 0),
                    "latest_synced_at": latest.isoformat() if hasattr(latest, "isoformat") else latest,
                }
        except Exception as exc:
            logger.warning("Failed reading knowledge corpus counts: %s", exc)

    return {
        "enabled": settings.ENABLE_LOCAL_HYBRID_CORPUS,
        "reachable": ok,
        "message": msg,
        "embedding_configured": embedding_client.is_configured,
        "embedding_model": embedding_client.model_name if embedding_client.is_configured else None,
        "embedding_dimensions": settings.EMBEDDING_DIMENSIONS,
        **counts,
    }


@router.get("/provision/{section_id}")
async def get_provision_hub(section_id: str) -> dict[str, Any]:
    """Taxmann-style All-About Provision Hub for a GST Section or Rule."""
    return await legal_graph.get_provision_hub(section_id)


@router.get("/coverage")
async def knowledge_coverage() -> dict[str, Any]:
    """Audits ingested GST statutory coverage against config/gst_manifest.yaml."""
    return await coverage_auditor.audit()
