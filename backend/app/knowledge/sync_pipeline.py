from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import date
from typing import Any
from urllib.parse import urlparse

from pgvector import Vector
from psycopg.types.json import Jsonb

from backend.app.core.config import settings
from backend.app.knowledge.chunker import chunk_legal_document, parse_indian_date
from backend.app.knowledge.db import KnowledgeDatabase, knowledge_db
from backend.app.knowledge.embeddings import EmbeddingClient, embedding_client
from backend.app.tools.fetcher import safe_fetcher
from backend.app.tools.html_parser import HTMLParser
from backend.app.tools.pdf_parser import PDFParser

logger = logging.getLogger(__name__)

_NOTIF_NO_RE = re.compile(r"Notification\s+No\.?\s*(\d+/\d{4}(?:[-\s]*[A-Za-z()]+)*)", re.IGNORECASE)
_CIRC_NO_RE = re.compile(r"Circular\s+No\.?\s*([\d/]+(?:-GST)?)", re.IGNORECASE)
_DOC_DATE_RE = re.compile(
    r"\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December),?\s+20\d{2}|\d{2}[-/.]\d{2}[-/.]20\d{2})\b",
    re.IGNORECASE,
)


def _extract_doc_date(text: str) -> date | None:
    m = _DOC_DATE_RE.search((text or "")[:3000])
    return parse_indian_date(m.group(1)) if m else None


class CorpusSyncPipeline:
    """Incremental SSRF-safe ingestion pipeline into PostgreSQL + pgvector."""

    def __init__(
        self,
        db: KnowledgeDatabase | None = None,
        embedder: EmbeddingClient | None = None,
    ) -> None:
        self.db = db or knowledge_db
        self.embedder = embedder or embedding_client

    async def ingest_document(
        self,
        url: str,
        title: str,
        text: str,
        tables: list[list[list[str]]] | None = None,
        doc_type_hint: str | None = None,
        source_tier: str | None = None,
        sha256_hash: str | None = None,
        canonical_key: str | None = None,
        document_date: date | None = None,
    ) -> dict[str, Any]:
        """Chunks, embeds, and upserts a GST document if new or content-modified."""
        clean_text = (text or "").strip()
        if not clean_text and not tables:
            return {"status": "skipped_empty", "url": url}

        digest = sha256_hash or hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
        c_key = canonical_key or url
        host = (urlparse(url).hostname or "").lower()
        resolved_tier, _, _ = settings.get_domain_authority_info(host)
        tier = source_tier or (resolved_tier if resolved_tier != "unverified_fallback" else "official")

        def _check_existing(conn) -> dict[str, Any] | None:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT doc_id::text, sha256_hash FROM legal_documents WHERE canonical_key = %s",
                    (c_key,),
                )
                return cur.fetchone()

        existing = await self.db.run(_check_existing)
        if existing and existing["sha256_hash"] == digest:
            return {"status": "unchanged", "doc_id": existing["doc_id"], "url": url}

        doc_id = str(uuid.uuid4())
        chunked = chunk_legal_document(
            doc_id=doc_id,
            title=title or url,
            text=clean_text,
            tables=tables,
            doc_type_hint=doc_type_hint,
        )

        vectors: list[list[float]] | None = None
        if self.embedder.is_configured and chunked.chunks:
            vectors = await self.embedder.embed_texts([c.retrieval_text for c in chunked.chunks])

        notif_m = _NOTIF_NO_RE.search(f"{title}\n{clean_text[:1500]}")
        circ_m = _CIRC_NO_RE.search(f"{title}\n{clean_text[:1500]}")
        doc_date = document_date or _extract_doc_date(clean_text)

        def _upsert_tx(conn) -> None:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM legal_documents WHERE canonical_key = %s", (c_key,))
                    cur.execute(
                        """
                        INSERT INTO legal_documents (
                            doc_id, canonical_key, title, url, domain, source_tier, doc_type,
                            notification_no, circular_no, document_date, sha256_hash
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc_id,
                            c_key,
                            title or url,
                            url,
                            host,
                            tier,
                            chunked.archetype,
                            notif_m.group(1).strip() if notif_m else None,
                            circ_m.group(1).strip() if circ_m else None,
                            doc_date,
                            digest,
                        ),
                    )
                    for p in chunked.parents:
                        cur.execute(
                            """
                            INSERT INTO legal_parent_units (
                                parent_id, doc_id, unit_index, section_or_rule, heading,
                                full_content, effective_date_note, valid_from, valid_to, metadata
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                p.parent_id,
                                p.doc_id,
                                p.unit_index,
                                p.section_or_rule,
                                p.heading,
                                p.full_content,
                                p.effective_date_note,
                                p.valid_from,
                                p.valid_to,
                                Jsonb(p.metadata),
                            ),
                        )
                    for idx, ch in enumerate(chunked.chunks):
                        vec_val = Vector(vectors[idx]) if vectors is not None and idx < len(vectors) else None
                        cur.execute(
                            """
                            INSERT INTO legal_chunks (
                                chunk_id, doc_id, parent_id, chunk_index, section_or_rule,
                                chunk_role, valid_from, valid_to, content, retrieval_text,
                                metadata, embedding
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                ch.chunk_id,
                                ch.doc_id,
                                ch.parent_id,
                                ch.chunk_index,
                                ch.section_or_rule,
                                ch.chunk_role,
                                ch.valid_from,
                                ch.valid_to,
                                ch.content,
                                ch.retrieval_text,
                                Jsonb(ch.metadata),
                                vec_val,
                            ),
                        )
                    for lnk in chunked.links:
                        cur.execute(
                            """
                            INSERT INTO provision_links (
                                source_entity, relation_type, target_entity, target_doc_id, provenance_url, notes
                            ) VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (source_entity, relation_type, target_entity) DO NOTHING
                            """,
                            (
                                lnk.source_entity,
                                lnk.relation_type,
                                lnk.target_entity,
                                doc_id,
                                url,
                                lnk.notes,
                            ),
                        )

        await self.db.run(_upsert_tx)
        return {
            "status": "ingested",
            "doc_id": doc_id,
            "url": url,
            "archetype": chunked.archetype,
            "parents": len(chunked.parents),
            "chunks": len(chunked.chunks),
            "links": len(chunked.links),
            "embedded": vectors is not None,
        }

    async def sync_url(
        self,
        url: str,
        doc_type_hint: str | None = None,
        allow_unverified: bool = False,
    ) -> dict[str, Any]:
        """Fetches an official HTML/PDF URL via SSRF-safe fetcher and ingests it incrementally."""
        outcome = await safe_fetcher.fetch(url, allow_unverified=allow_unverified)
        if outcome.is_pdf:
            parsed = PDFParser.parse_pdf_bytes(outcome.content_bytes)
            title = parsed.get("title") or url
            text = parsed.get("clean_text") or parsed.get("text") or ""
            tables = parsed.get("tables") or []
        else:
            html_str = outcome.content_bytes.decode("utf-8", errors="ignore")
            parsed = HTMLParser.parse_html(html_str, base_url=outcome.final_url)
            title = parsed.get("title") or url
            text = parsed.get("text") or ""
            tables = parsed.get("tables") or []

        return await self.ingest_document(
            url=outcome.final_url or url,
            title=title,
            text=text,
            tables=tables,
            doc_type_hint=doc_type_hint,
            sha256_hash=outcome.sha256_hash,
        )


sync_pipeline = CorpusSyncPipeline()
