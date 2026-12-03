from __future__ import annotations

import logging
import re
from typing import Any

from backend.app.knowledge.db import KnowledgeDatabase, knowledge_db

logger = logging.getLogger(__name__)


def normalize_provision_label(raw: str) -> str:
    """Normalizes section/rule strings for graph lookup (e.g. 'sec. 16(4)' -> 'Section 16(4)')."""
    s = re.sub(r"\s+", " ", (raw or "").strip())
    s = re.sub(r"^(?:sec\.?)\s+", "Section ", s, flags=re.IGNORECASE)
    s = re.sub(r"^(?:r\.?)\s+", "Rule ", s, flags=re.IGNORECASE)
    return s


def _base_provision_prefix(label: str) -> str:
    """Extracts parent section stem (e.g. 'Section 16(4)' -> 'Section 16')."""
    m = re.match(r"^((?:Section|Rule)\s+\d+[A-Za-z]?)", label.strip(), flags=re.IGNORECASE)
    return m.group(1) if m else label.strip()


class LegalGraphService:
    """Provides Taxmann-style All-About provision hubs and Check Viability precedent metadata."""

    def __init__(self, db: KnowledgeDatabase | None = None) -> None:
        self.db = db or knowledge_db

    async def get_provision_hub(self, section_or_rule: str, limit: int = 25) -> dict[str, Any]:
        """Returns All-About view: parent units, linked notifications/circulars, and case viability."""
        norm = normalize_provision_label(section_or_rule)
        base = _base_provision_prefix(norm)
        like_pat = f"%{base}%"

        if not self.db.is_configured:
            return {
                "provision": norm,
                "parent_units": [],
                "links": [],
                "case_laws": [],
                "db_available": False,
            }

        def _query(conn) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT p.parent_id::text, p.doc_id::text, p.section_or_rule, p.heading,
                           p.full_content, p.effective_date_note, p.valid_from, p.valid_to,
                           d.title, d.url, d.doc_type, d.source_tier, d.document_date
                    FROM legal_parent_units p
                    JOIN legal_documents d ON d.doc_id = p.doc_id
                    WHERE d.is_active = TRUE
                      AND (lower(p.section_or_rule) = lower(%s) OR p.section_or_rule ILIKE %s)
                    ORDER BY d.doc_type, p.unit_index
                    LIMIT %s
                    """,
                    (norm, like_pat, limit),
                )
                parent_rows = cur.fetchall()

                cur.execute(
                    """
                    SELECT l.source_entity, l.relation_type, l.target_entity,
                           l.target_doc_id::text, l.effective_date, l.provenance_url, l.notes,
                           d.title AS target_title, d.url AS target_url, d.doc_type AS target_doc_type
                    FROM provision_links l
                    LEFT JOIN legal_documents d ON d.doc_id = l.target_doc_id
                    WHERE lower(l.source_entity) = lower(%s)
                       OR lower(l.target_entity) = lower(%s)
                       OR l.source_entity ILIKE %s
                       OR l.target_entity ILIKE %s
                    ORDER BY l.relation_type, l.link_id
                    LIMIT %s
                    """,
                    (norm, norm, like_pat, like_pat, limit),
                )
                link_rows = cur.fetchall()

                cur.execute(
                    """
                    SELECT d.doc_id::text, d.title, d.url, d.document_date,
                           cv.court_level, cv.status AS viability_status, cv.notes AS viability_notes
                    FROM legal_documents d
                    LEFT JOIN case_viability cv ON cv.case_doc_id = d.doc_id
                    WHERE d.doc_type = 'case_law'
                      AND EXISTS (
                          SELECT 1 FROM legal_parent_units p
                          WHERE p.doc_id = d.doc_id
                            AND (p.section_or_rule ILIKE %s OR p.full_content ILIKE %s)
                      )
                    ORDER BY d.document_date DESC NULLS LAST
                    LIMIT %s
                    """,
                    (like_pat, like_pat, limit),
                )
                case_rows = cur.fetchall()
            return parent_rows, link_rows, case_rows

        try:
            parent_rows, link_rows, case_rows = await self.db.run(_query)
            return {
                "provision": norm,
                "parent_units": parent_rows,
                "links": link_rows,
                "case_laws": case_rows,
                "db_available": True,
            }
        except Exception as exc:
            logger.warning("Provision hub lookup failed for '%s': %s", norm, exc)
            return {
                "provision": norm,
                "parent_units": [],
                "links": [],
                "case_laws": [],
                "db_available": False,
                "error": str(exc),
            }

    async def expand_provision_context(
        self,
        target_sections: list[str],
        limit: int = 8,
    ) -> dict[str, Any]:
        """Deterministically pulls linked Notifications/Circulars/Rules for target sections."""
        if not target_sections or not self.db.is_configured:
            return {"linked_entities": [], "links": []}

        def _query(conn) -> list[dict[str, Any]]:
            collected: list[dict[str, Any]] = []
            with conn.cursor() as cur:
                for raw_sec in target_sections[:5]:
                    norm = normalize_provision_label(raw_sec)
                    base = _base_provision_prefix(norm)
                    cur.execute(
                        """
                        SELECT source_entity, relation_type, target_entity, provenance_url, notes
                        FROM provision_links
                        WHERE lower(source_entity) = lower(%s)
                           OR lower(target_entity) = lower(%s)
                           OR source_entity ILIKE %s
                           OR target_entity ILIKE %s
                        LIMIT %s
                        """,
                        (norm, norm, f"%{base}%", f"%{base}%", limit),
                    )
                    collected.extend(cur.fetchall())
            return collected

        try:
            links = await self.db.run(_query)
            linked_entities: list[str] = []
            seen_entities: set[str] = set()
            for row in links:
                for ent in (row.get("source_entity", ""), row.get("target_entity", "")):
                    ent_l = ent.lower()
                    if ent and ent_l not in seen_entities:
                        seen_entities.add(ent_l)
                        linked_entities.append(ent)
            return {
                "linked_entities": linked_entities[:limit],
                "links": links[:limit],
            }
        except Exception as exc:
            logger.warning("Legal graph context expansion failed: %s", exc)
            return {"linked_entities": [], "links": []}


legal_graph = LegalGraphService()
