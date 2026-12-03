from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any

from pgvector import Vector

from backend.app.core.config import settings
from backend.app.knowledge.db import KnowledgeDatabase, knowledge_db
from backend.app.knowledge.embeddings import EmbeddingClient, embedding_client

logger = logging.getLogger(__name__)

_FY_RANGE_RE = re.compile(r"\b(?:FY\s*)?(20\d{2})\s*[-–/]\s*(\d{2,4})\b", re.IGNORECASE)
_NOTIF_OR_CIRC_RE = re.compile(
    r"(?:Section|Rule|Notification\s+No\.?|Circular\s+No\.?)\s*[\dA-Za-z()/\-]+",
    re.IGNORECASE,
)

# Role multipliers prioritizing binding holdings and primary statutes over party contentions
_ROLE_WEIGHTS: dict[str, float] = {
    "held": 1.25,
    "headnote": 1.20,
    "circular_qa": 1.15,
    "table_row": 1.15,
    "operative": 1.05,
    "proviso": 1.05,
    "explanation": 1.00,
    "analysis": 0.95,
    "facts": 0.85,
    "respondent_arg": 0.75,
    "petitioner_arg": 0.70,
    "historical_version": 0.90,
}


def parse_fy_window(financial_year: str | None) -> tuple[date, date] | None:
    """Parses 'FY 2019-20' -> (2019-04-01, 2020-03-31)."""
    if not financial_year:
        return None
    m = _FY_RANGE_RE.search(financial_year)
    if not m:
        return None
    start_year = int(m.group(1))
    end_raw = m.group(2)
    end_year = int(end_raw) if len(end_raw) == 4 else (start_year // 100) * 100 + int(end_raw)
    if end_year < start_year:
        end_year += 100
    try:
        return date(start_year, 4, 1), date(end_year, 3, 31)
    except ValueError:
        return None


def compute_rrf_score(
    lexical_rank: int | None,
    semantic_rank: int | None,
    k: int = 60,
    role_weight: float = 1.0,
    viability_status: str | None = None,
) -> float:
    """Computes Reciprocal Rank Fusion score weighted by legal chunk role and judicial viability."""
    base = 0.0
    if lexical_rank is not None and lexical_rank > 0:
        base += 1.0 / (k + lexical_rank)
    if semantic_rank is not None and semantic_rank > 0:
        base += 1.0 / (k + semantic_rank)
    viability_mult = 0.40 if (viability_status or "").lower() in ("overruled", "reversed", "superseded_by_statute") else 1.0
    return base * role_weight * viability_mult


class HybridRetriever:
    """PostgreSQL tsvector/pg_trgm + pgvector HNSW RRF retriever with Parent Unit hydration."""

    def __init__(
        self,
        db: KnowledgeDatabase | None = None,
        embedder: EmbeddingClient | None = None,
    ) -> None:
        self.db = db or knowledge_db
        self.embedder = embedder or embedding_client

    async def search_parents(
        self,
        query: str,
        target_sections: list[str] | None = None,
        financial_year: str | None = None,
        include_historical: bool = False,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Executes Hybrid RRF search on child chunks and hydrates distinct legal_parent_units."""
        if not self.db.is_configured or not (query or "").strip():
            return []

        limit = int(top_k or settings.HYBRID_TOP_K)
        rrf_k = int(settings.HYBRID_RRF_K)
        max_parent_chars = int(settings.MAX_PARENT_HYDRATION_CHARS)

        fy_window = parse_fy_window(financial_year) if include_historical else None
        section_patterns = [f"%{s.strip()}%" for s in (target_sections or []) if s and s.strip()]
        if not section_patterns:
            extracted_refs = _NOTIF_OR_CIRC_RE.findall(query)
            section_patterns = [f"%{ref.strip()}%" for ref in extracted_refs[:4]]
        primary_sec_like = section_patterns[0] if section_patterns else f"%{query[:40].strip()}%"

        query_vec = await self.embedder.embed_query(query) if self.embedder.is_configured else None
        fy_end = fy_window[1] if fy_window else date.today()
        fy_start = fy_window[0] if fy_window else date(2017, 7, 1)

        def _query(conn) -> list[dict[str, Any]]:
            with conn.cursor() as cur:
                if query_vec is not None:
                    vec_param = Vector(query_vec)
                    sql = """
                    WITH filtered_chunks AS (
                        SELECT c.chunk_id, c.parent_id, c.doc_id, c.section_or_rule,
                               c.chunk_role, c.content, c.retrieval_text, c.tsv, c.embedding
                        FROM legal_chunks c
                        JOIN legal_documents d ON d.doc_id = c.doc_id
                        WHERE d.is_active = TRUE
                          AND (
                              (%s = FALSE AND c.chunk_role <> 'historical_version')
                              OR (
                                  %s = TRUE
                                  AND (c.valid_from IS NULL OR c.valid_from <= %s)
                                  AND (c.valid_to IS NULL OR c.valid_to >= %s)
                              )
                          )
                    ),
                    lexical AS (
                        SELECT chunk_id,
                               ROW_NUMBER() OVER (
                                   ORDER BY (
                                       ts_rank_cd(tsv, websearch_to_tsquery('english', %s))
                                       + CASE WHEN section_or_rule ILIKE %s THEN 0.5 ELSE 0.0 END
                                   ) DESC
                               ) AS rnk
                        FROM filtered_chunks
                        WHERE tsv @@ websearch_to_tsquery('english', %s)
                           OR section_or_rule ILIKE %s
                        LIMIT 50
                    ),
                    semantic AS (
                        SELECT chunk_id,
                               ROW_NUMBER() OVER (ORDER BY embedding <=> %s) AS rnk
                        FROM filtered_chunks
                        WHERE embedding IS NOT NULL
                        ORDER BY embedding <=> %s
                        LIMIT 50
                    ),
                    candidates AS (
                        SELECT COALESCE(l.chunk_id, s.chunk_id) AS chunk_id,
                               l.rnk AS lex_rnk,
                               s.rnk AS sem_rnk
                        FROM lexical l
                        FULL OUTER JOIN semantic s ON l.chunk_id = s.chunk_id
                    )
                    SELECT fc.chunk_id::text, fc.parent_id::text, fc.doc_id::text,
                           fc.section_or_rule, fc.chunk_role, fc.content AS matched_snippet,
                           p.heading, p.full_content, p.effective_date_note,
                           d.title, d.url, d.domain, d.source_tier, d.doc_type,
                           d.document_date, d.sha256_hash, d.canonical_key,
                           cv.status AS viability_status, cv.notes AS viability_notes,
                           cand.lex_rnk, cand.sem_rnk
                    FROM candidates cand
                    JOIN filtered_chunks fc ON fc.chunk_id = cand.chunk_id
                    JOIN legal_parent_units p ON p.parent_id = fc.parent_id
                    JOIN legal_documents d ON d.doc_id = fc.doc_id
                    LEFT JOIN case_viability cv ON cv.case_doc_id = d.doc_id
                    LIMIT 60
                    """
                    params: tuple[Any, ...] = (
                        include_historical,
                        include_historical,
                        fy_end,
                        fy_start,
                        query,
                        primary_sec_like,
                        query,
                        primary_sec_like,
                        vec_param,
                        vec_param,
                    )
                else:
                    sql = """
                    WITH filtered_chunks AS (
                        SELECT c.chunk_id, c.parent_id, c.doc_id, c.section_or_rule,
                               c.chunk_role, c.content, c.retrieval_text, c.tsv
                        FROM legal_chunks c
                        JOIN legal_documents d ON d.doc_id = c.doc_id
                        WHERE d.is_active = TRUE
                          AND (
                              (%s = FALSE AND c.chunk_role <> 'historical_version')
                              OR (
                                  %s = TRUE
                                  AND (c.valid_from IS NULL OR c.valid_from <= %s)
                                  AND (c.valid_to IS NULL OR c.valid_to >= %s)
                              )
                          )
                    ),
                    lexical AS (
                        SELECT chunk_id,
                               ROW_NUMBER() OVER (
                                   ORDER BY (
                                       ts_rank_cd(tsv, websearch_to_tsquery('english', %s))
                                       + CASE WHEN section_or_rule ILIKE %s THEN 0.5 ELSE 0.0 END
                                   ) DESC
                               ) AS rnk
                        FROM filtered_chunks
                        WHERE tsv @@ websearch_to_tsquery('english', %s)
                           OR section_or_rule ILIKE %s
                        LIMIT 50
                    )
                    SELECT fc.chunk_id::text, fc.parent_id::text, fc.doc_id::text,
                           fc.section_or_rule, fc.chunk_role, fc.content AS matched_snippet,
                           p.heading, p.full_content, p.effective_date_note,
                           d.title, d.url, d.domain, d.source_tier, d.doc_type,
                           d.document_date, d.sha256_hash, d.canonical_key,
                           cv.status AS viability_status, cv.notes AS viability_notes,
                           l.rnk AS lex_rnk, NULL::bigint AS sem_rnk
                    FROM lexical l
                    JOIN filtered_chunks fc ON fc.chunk_id = l.chunk_id
                    JOIN legal_parent_units p ON p.parent_id = fc.parent_id
                    JOIN legal_documents d ON d.doc_id = fc.doc_id
                    LEFT JOIN case_viability cv ON cv.case_doc_id = d.doc_id
                    LIMIT 60
                    """
                    params = (
                        include_historical,
                        include_historical,
                        fy_end,
                        fy_start,
                        query,
                        primary_sec_like,
                        query,
                        primary_sec_like,
                    )
                cur.execute(sql, params)
                return cur.fetchall()

        try:
            rows = await self.db.run(_query)
        except Exception as exc:
            logger.warning("Hybrid PostgreSQL retrieval failed (%s); caller may escalate to live search", exc)
            return []

        by_parent: dict[str, dict[str, Any]] = {}
        for row in rows:
            role_weight = _ROLE_WEIGHTS.get(row.get("chunk_role", "operative"), 1.0)
            score = compute_rrf_score(
                lexical_rank=row.get("lex_rnk"),
                semantic_rank=row.get("sem_rnk"),
                k=rrf_k,
                role_weight=role_weight,
                viability_status=row.get("viability_status"),
            )
            pid = row["parent_id"]
            existing = by_parent.get(pid)
            if existing is None or score > existing["rrf_score"]:
                item = dict(row)
                item["rrf_score"] = score
                item["full_content"] = (item.get("full_content") or "")[:max_parent_chars]
                by_parent[pid] = item

        ranked = sorted(by_parent.values(), key=lambda x: x["rrf_score"], reverse=True)
        return ranked[:limit]

    async def retrieve_as_evidence_records(
        self,
        query: str,
        target_sections: list[str] | None = None,
        financial_year: str | None = None,
        include_historical: bool = False,
        top_k: int | None = None,
        start_index: int = 1,
    ) -> list[dict[str, Any]]:
        """Retrieves hydrated parent units and formats them as ResearchState evidence_records."""
        hits = await self.search_parents(
            query=query,
            target_sections=target_sections,
            financial_year=financial_year,
            include_historical=include_historical,
            top_k=top_k,
        )
        records: list[dict[str, Any]] = []
        for offset, hit in enumerate(hits):
            idx = start_index + offset
            domain = hit.get("domain") or ""
            tier = hit.get("source_tier") or "official"
            _, _, authority = settings.get_domain_authority_info(domain)
            viability = hit.get("viability_status")
            excerpt = hit.get("full_content") or hit.get("matched_snippet") or ""
            if viability and viability.lower() in ("overruled", "reversed", "superseded_by_statute"):
                excerpt = (
                    f"[PRECEDENT VIABILITY ALERT: {viability.upper()}"
                    + (f" — {hit['viability_notes']}" if hit.get("viability_notes") else "")
                    + "]\n"
                    + excerpt
                )
            doc_date = hit.get("document_date")
            records.append({
                "source_id": f"SRC-{idx:03d}",
                "title": hit.get("title") or f"GST Statutory Source {idx}",
                "url": hit.get("url") or "",
                "authority": authority,
                "source_tier": tier,
                "fetch_status": "fetched",
                "document_type": hit.get("doc_type", "Statutory Source"),
                "section_or_rule": hit.get("section_or_rule") or "General Statutory Framework",
                "excerpt": excerpt,
                "document_date": doc_date.isoformat() if hasattr(doc_date, "isoformat") else (str(doc_date) if doc_date else "Date Not Stated in Extract"),
                "sha256_hash": hit.get("sha256_hash") or "",
                "canonical_key": hit.get("canonical_key") or "",
                "verified": tier != "unverified_fallback",
                "parent_id": hit.get("parent_id"),
                "chunk_role": hit.get("chunk_role"),
                "viability_status": viability,
                "rrf_score": round(float(hit.get("rrf_score", 0.0)), 6),
            })
        return records


hybrid_retriever = HybridRetriever()
