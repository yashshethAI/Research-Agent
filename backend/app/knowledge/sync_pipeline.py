from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from collections import deque
from datetime import date
from typing import Any, Callable
from urllib.parse import urlparse

from pgvector import Vector
from psycopg.types.json import Jsonb

from backend.app.core.config import settings
from backend.app.knowledge.chunker import chunk_legal_document, parse_indian_date
from backend.app.knowledge.db import KnowledgeDatabase, knowledge_db
from backend.app.knowledge.embeddings import EmbeddingClient, embedding_client
from backend.app.tools.evidence_extractor import (
    detect_bot_block,
    detect_error_or_404_page,
    detect_spa_shell,
    is_utility_or_homepage_url,
)
from backend.app.tools.fetcher import safe_fetcher
from backend.app.tools.html_parser import HTMLParser
from backend.app.tools.pdf_parser import PDFParser
from backend.app.tools.source_validator import SourceValidator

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


def infer_doc_type_hint(url: str, label: str = "", fallback: str | None = None) -> str | None:
    """Infers GST document archetype from URL path and anchor label."""
    combined = f"{url} {label}".lower()
    if any(k in combined for k in ("rate-notif", "ct-rate", "igst-rate", "tax-rate")):
        return "rate_notification"
    if "circular" in combined:
        return "circular"
    if "notification" in combined:
        return "amending_notification"
    if any(k in combined for k in ("judgment", "judgement", "order", "gstat", "highcourt", "sci.gov")):
        return "case_law"
    if any(k in combined for k in ("act", "rule", "statute")):
        return "bare_act"
    return fallback


class CorpusSyncPipeline:
    """Incremental SSRF-safe ingestion & recursive official-portal crawler into PostgreSQL + pgvector."""

    def __init__(
        self,
        db: KnowledgeDatabase | None = None,
        embedder: EmbeddingClient | None = None,
    ) -> None:
        self.db = db or knowledge_db
        self.embedder = embedder or embedding_client
        # Strict Tier 1 official-only validator for crawling (never Tier 2/3)
        self._official_validator = SourceValidator(
            allowed_domains=settings.official_domains,
            enforce_official=True,
            blocked_domains=settings.blocked_domains,
        )

    def is_official_crawl_url(self, url: str) -> bool:
        """Returns True iff url belongs to Tier 1 official_domains, passes SSRF, and is not a portal utility page."""
        if is_utility_or_homepage_url(url):
            return False
        ok, _ = self._official_validator.validate_url(url, allow_unverified=False)
        return ok

    async def _record_crawl_status(
        self,
        url: str,
        status: str,
        parent_url: str | None = None,
        depth: int = 0,
        doc_type_hint: str | None = None,
        http_status: int | None = None,
        sha256_hash: str | None = None,
        error_message: str | None = None,
    ) -> None:
        if not self.db.is_configured:
            return
        domain = (urlparse(url).hostname or "").lower()

        def _upsert(conn) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO crawl_urls (
                        url, parent_url, domain, depth, doc_type_hint, status,
                        http_status, sha256_hash, error_message, last_crawled_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (url) DO UPDATE SET
                        parent_url = COALESCE(EXCLUDED.parent_url, crawl_urls.parent_url),
                        depth = LEAST(crawl_urls.depth, EXCLUDED.depth),
                        doc_type_hint = COALESCE(EXCLUDED.doc_type_hint, crawl_urls.doc_type_hint),
                        status = EXCLUDED.status,
                        http_status = COALESCE(EXCLUDED.http_status, crawl_urls.http_status),
                        sha256_hash = COALESCE(EXCLUDED.sha256_hash, crawl_urls.sha256_hash),
                        error_message = EXCLUDED.error_message,
                        last_crawled_at = NOW()
                    """,
                    (
                        url,
                        parent_url,
                        domain,
                        depth,
                        doc_type_hint,
                        status,
                        http_status,
                        sha256_hash,
                        error_message[:500] if error_message else None,
                    ),
                )

        try:
            await self.db.run(_upsert)
        except Exception as exc:
            logger.debug("Failed recording crawl_urls status for '%s': %s", url, exc)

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
        parent_url: str | None = None,
        depth: int = 0,
        discover_links: bool = False,
        use_playwright_for_spa: bool = True,
    ) -> dict[str, Any]:
        """Fetches an official HTML/PDF/SPA URL, applies quality gates, ingests, and optionally discovers child links."""
        outcome = await safe_fetcher.fetch(url, allow_unverified=allow_unverified)
        final_url = outcome.url or url
        is_pdf = "pdf" in (outcome.content_type or "").lower() or final_url.lower().endswith(".pdf")

        if is_pdf:
            parsed = PDFParser.parse_pdf_bytes(outcome.content)
            title = parsed.get("title") or final_url
            text = parsed.get("clean_text") or parsed.get("text") or ""
            tables = parsed.get("tables") or []
            if parsed.get("page_count", 0) > 0 and len(text.strip()) < 100 and not tables:
                await self._record_crawl_status(
                    url=final_url,
                    status="needs_ocr",
                    parent_url=parent_url,
                    depth=depth,
                    doc_type_hint=doc_type_hint,
                    http_status=outcome.status_code,
                    sha256_hash=outcome.sha256_hash,
                    error_message="Scanned/image-only PDF yielded <100 chars",
                )
                return {"status": "needs_ocr", "url": final_url, "discovered_links": []}

            res = await self.ingest_document(
                url=final_url,
                title=title,
                text=text,
                tables=tables,
                doc_type_hint=doc_type_hint,
                sha256_hash=outcome.sha256_hash,
            )
            await self._record_crawl_status(
                url=final_url,
                status=res["status"],
                parent_url=parent_url,
                depth=depth,
                doc_type_hint=doc_type_hint,
                http_status=outcome.status_code,
                sha256_hash=outcome.sha256_hash,
            )
            return {**res, "discovered_links": []}

        # HTML / SPA Path
        html_str = outcome.content.decode("utf-8", errors="ignore")
        parsed = HTMLParser.parse_html(html_str, base_url=final_url)
        title = parsed.get("title") or final_url
        text = parsed.get("text") or ""
        tables = parsed.get("tables") or []
        xhr_urls: list[str] = []

        if detect_error_or_404_page(title, text):
            await self._record_crawl_status(
                url=final_url,
                status="soft_404",
                parent_url=parent_url,
                depth=depth,
                doc_type_hint=doc_type_hint,
                http_status=outcome.status_code,
                error_message="Soft-404 / Page Not Found detected",
            )
            return {"status": "soft_404", "url": final_url, "discovered_links": []}

        if detect_bot_block(html_str, text):
            await self._record_crawl_status(
                url=final_url,
                status="blocked",
                parent_url=parent_url,
                depth=depth,
                doc_type_hint=doc_type_hint,
                http_status=outcome.status_code,
                error_message="WAF / CAPTCHA block detected",
            )
            return {"status": "blocked", "url": final_url, "discovered_links": []}

        # Conditional Playwright SPA fallback (DOM + XHR JSON/PDF capture)
        if use_playwright_for_spa and (detect_spa_shell(html_str, text) or len(text.strip()) < 250):
            rendered_doc, captured = await safe_fetcher.fetch_rendered_with_assets(final_url)
            xhr_urls = captured
            if rendered_doc is not None:
                html_str = rendered_doc.content.decode("utf-8", errors="ignore")
                parsed = HTMLParser.parse_html(html_str, base_url=final_url)
                title = parsed.get("title") or title
                text = parsed.get("text") or text
                tables = parsed.get("tables") or tables
                outcome = rendered_doc

                if detect_bot_block(html_str, text):
                    await self._record_crawl_status(
                        url=final_url,
                        status="blocked",
                        parent_url=parent_url,
                        depth=depth,
                        doc_type_hint=doc_type_hint,
                        http_status=200,
                        error_message="WAF / CAPTCHA block after Playwright render",
                    )
                    return {"status": "blocked", "url": final_url, "discovered_links": []}

        discovered_links: list[dict[str, str]] = []
        if discover_links:
            seen_child: set[str] = set()
            for item in HTMLParser.extract_links(html_str, base_url=final_url):
                u = item["url"]
                if u not in seen_child and self.is_official_crawl_url(u):
                    seen_child.add(u)
                    discovered_links.append({
                        "url": u,
                        "doc_type_hint": infer_doc_type_hint(u, item.get("label", ""), doc_type_hint) or "",
                    })
            for u in xhr_urls:
                if u not in seen_child and self.is_official_crawl_url(u):
                    seen_child.add(u)
                    discovered_links.append({
                        "url": u,
                        "doc_type_hint": infer_doc_type_hint(u, "", doc_type_hint) or "",
                    })

        # Treat link-heavy portal directories with sparse prose as index_only so they don't clutter RAG
        is_index_page = len(discovered_links) >= 8 and len(text.strip()) < 1500 and not tables
        if is_index_page or (len(text.strip()) < 200 and not tables):
            status_label = "index_only" if discovered_links else "skipped_empty"
            await self._record_crawl_status(
                url=final_url,
                status=status_label,
                parent_url=parent_url,
                depth=depth,
                doc_type_hint=doc_type_hint,
                http_status=outcome.status_code,
                sha256_hash=outcome.sha256_hash,
            )
            return {"status": status_label, "url": final_url, "discovered_links": discovered_links}

        res = await self.ingest_document(
            url=final_url,
            title=title,
            text=text,
            tables=tables,
            doc_type_hint=doc_type_hint,
            sha256_hash=outcome.sha256_hash,
        )
        await self._record_crawl_status(
            url=final_url,
            status=res["status"],
            parent_url=parent_url,
            depth=depth,
            doc_type_hint=doc_type_hint,
            http_status=outcome.status_code,
            sha256_hash=outcome.sha256_hash,
        )
        return {**res, "discovered_links": discovered_links}

    async def _get_completed_crawl_urls(self) -> set[str]:
        if not self.db.is_configured:
            return set()

        def _query(conn) -> list[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT url FROM crawl_urls WHERE status IN ('ingested', 'unchanged', 'needs_ocr', 'soft_404')"
                )
                return cur.fetchall()

        try:
            rows = await self.db.run(_query)
            return {r["url"] for r in rows if r.get("url")}
        except Exception:
            return set()

    async def crawl_official_sources(
        self,
        seed_urls: list[tuple[str, str | None]],
        max_depth: int | None = None,
        max_pages: int | None = None,
        delay_seconds: float | None = None,
        use_playwright_for_spa: bool = True,
        skip_existing: bool = True,
        progress_callback: Callable[[int, int, int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Recursively crawls Tier 1 official portals (HTML + PDF + Angular SPA) up to max_depth/max_pages."""
        depth_limit = settings.CRAWL_MAX_DEPTH if max_depth is None else max_depth
        page_limit = settings.CRAWL_MAX_PAGES_PER_RUN if max_pages is None else max_pages
        delay = settings.CRAWL_DELAY_SECONDS if delay_seconds is None else delay_seconds

        await self.db.open()
        already_done = await self._get_completed_crawl_urls() if skip_existing else set()

        queue: deque[tuple[str, str | None, int, str | None]] = deque()
        queued_or_visited: set[str] = set()
        for u, hint in seed_urls:
            if u not in queued_or_visited:
                queued_or_visited.add(u)
                queue.append((u, hint, 0, None))

        results: list[dict[str, Any]] = []
        counts: dict[str, int] = {}

        while queue and len(results) < page_limit:
            url, hint, depth, parent_url = queue.popleft()
            if skip_existing and depth > 0 and url in already_done:
                counts["skipped_existing"] = counts.get("skipped_existing", 0) + 1
                continue

            discover = depth < depth_limit
            try:
                res = await self.sync_url(
                    url=url,
                    doc_type_hint=hint,
                    allow_unverified=False,
                    parent_url=parent_url,
                    depth=depth,
                    discover_links=discover,
                    use_playwright_for_spa=use_playwright_for_spa,
                )
                status = res.get("status", "unknown")
                counts[status] = counts.get(status, 0) + 1
                clean_res = {k: v for k, v in res.items() if k != "discovered_links"}
                results.append(clean_res)

                if discover:
                    for child in res.get("discovered_links") or []:
                        c_url = child["url"]
                        if c_url not in queued_or_visited:
                            if skip_existing and c_url in already_done:
                                continue
                            queued_or_visited.add(c_url)
                            queue.append((c_url, child.get("doc_type_hint") or hint, depth + 1, url))
            except Exception as exc:
                logger.warning("Crawl failed for '%s': %s", url, exc)
                await self._record_crawl_status(
                    url=url,
                    status="error",
                    parent_url=parent_url,
                    depth=depth,
                    doc_type_hint=hint,
                    error_message=f"{type(exc).__name__}: {exc}",
                )
                counts["error"] = counts.get("error", 0) + 1
                clean_res = {"status": "error", "url": url, "error": str(exc)}
                results.append(clean_res)

            if progress_callback is not None:
                try:
                    progress_callback(len(results), page_limit, len(queue), clean_res)
                except Exception:
                    pass

            if delay > 0 and queue and len(results) < page_limit:
                await asyncio.sleep(delay)

        return {
            "processed": len(results),
            "remaining_in_queue": len(queue),
            "counts": counts,
            "results": results,
        }

    async def get_retryable_error_urls(self, limit: int = 50) -> list[tuple[str, str | None]]:
        """Fetches failed/blocked crawl_urls for --retry-errors runs."""
        if not self.db.is_configured:
            return []

        def _query(conn) -> list[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT url, doc_type_hint
                    FROM crawl_urls
                    WHERE status IN ('error', 'blocked')
                    ORDER BY last_crawled_at ASC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return cur.fetchall()

        rows = await self.db.run(_query)
        return [(r["url"], r.get("doc_type_hint")) for r in rows]


sync_pipeline = CorpusSyncPipeline()
