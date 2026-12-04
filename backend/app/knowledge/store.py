from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from calendar import monthrange
from pathlib import Path
from typing import Any

from backend.app.knowledge.seed_data import (
    SEED_COMPANION_LINKS,
    SEED_DOCUMENTS,
    SEED_LEGAL_UNITS,
    SEED_STATUTORY_INDEX,
)

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent.parent / "data" / "gst_knowledge.sqlite"

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_CITATION_EXTRACT_RE = re.compile(
    r"(?:Section|Sec\.?|Rule|Notification\s+No\.?|Circular\s+No\.?)\s*[\dA-Za-z()/\-]+(?:\s+(?:CGST|IGST))?",
    re.IGNORECASE,
)


def normalize_citation_key(raw: str) -> str:
    """Normalizes section/rule/notification/circular identifiers for canonical index lookup."""
    s = re.sub(r"\s+", " ", (raw or "").strip().lower())
    s = re.sub(r"^sec\.?\s+", "section ", s)
    s = re.sub(r"^(notification|circular)\s+no\.?\s+", r"\1 ", s)
    s = re.sub(r"\s+(?:act|rules?),?\s*20\d{2}$", "", s)
    return s.strip(" .,;:")


def normalize_transaction_date(raw: str | None) -> str | None:
    """Converts common Indian GST date/month/FY strings into an ISO YYYY-MM-DD comparison anchor."""
    s = (raw or "").strip()
    if not s:
        return None
    if re.match(r"^20\d{2}-\d{2}-\d{2}$", s):
        return s
    ym = re.match(r"^(20\d{2})-(\d{2})$", s)
    if ym:
        y, m = int(ym.group(1)), int(ym.group(2))
        return f"{y:04d}-{m:02d}-{monthrange(y, m)[1]:02d}"

    dmy = re.match(
        r"^(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(20\d{2})$",
        s,
        re.IGNORECASE,
    )
    if dmy:
        day = int(dmy.group(1))
        month = _MONTH_MAP.get(dmy.group(2).lower())
        year = int(dmy.group(3))
        if month:
            return f"{year:04d}-{month:02d}-{min(day, monthrange(year, month)[1]):02d}"

    my = re.match(r"^([A-Za-z]+)\s+(20\d{2})$", s, re.IGNORECASE)
    if my:
        month = _MONTH_MAP.get(my.group(1).lower())
        year = int(my.group(2))
        if month:
            return f"{year:04d}-{month:02d}-{monthrange(year, month)[1]:02d}"

    fy = re.match(r"^(?:FY\s*)?(20\d{2})[-/–](\d{2,4})$", s, re.IGNORECASE)
    if fy:
        end_part = fy.group(2)
        end_year = int(end_part) if len(end_part) == 4 else int(f"{fy.group(1)[:2]}{end_part}")
        return f"{end_year:04d}-03-31"

    return None


def _build_fts_query(query: str) -> str:
    """Builds a safe FTS5 OR expression from tokens (escaping punctuation like parentheses/slashes)."""
    tokens = re.findall(r"[A-Za-z0-9]{2,}", (query or "").lower())
    stopwords = {"the", "and", "for", "with", "under", "what", "when", "does", "this", "that", "from", "into", "gst"}
    filtered = [t for t in dict.fromkeys(tokens) if t not in stopwords] or list(dict.fromkeys(tokens))
    if not filtered:
        return ""
    return " OR ".join(f'"{tok}"' for tok in filtered[:14])


class KnowledgeStore:
    """SQLite + FTS5 Tier 0 primary GST legal corpus with temporal filtering & hierarchical expansion."""

    def __init__(self, db_path: str | Path | None = None, auto_seed: bool = True):
        self.db_path = str(db_path or _DEFAULT_DB_PATH)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._initialize_schema()
        if auto_seed and self.count_units() == 0:
            self.seed_baseline_corpus()

    def _initialize_schema(self) -> None:
        schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        with self._lock:
            self._conn.executescript(schema_sql)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def count_units(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM legal_units").fetchone()
            return int(row["cnt"]) if row else 0

    def get_snapshot_info(self) -> dict[str, Any]:
        with self._lock:
            doc_cnt = self._conn.execute("SELECT COUNT(*) AS cnt FROM documents").fetchone()["cnt"]
            unit_cnt = self._conn.execute("SELECT COUNT(*) AS cnt FROM legal_units").fetchone()["cnt"]
            idx_cnt = self._conn.execute("SELECT COUNT(*) AS cnt FROM statutory_index").fetchone()["cnt"]
            return {
                "engine": "sqlite+fts5",
                "db_path": self.db_path,
                "documents": int(doc_cnt),
                "legal_units": int(unit_cnt),
                "statutory_index_entries": int(idx_cnt),
            }

    def upsert_document(self, doc: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO documents (
                    document_id, document_type, document_number, title, authority, jurisdiction,
                    category, issue_date, effective_from, effective_to, status, amends_json,
                    amended_by_json, sections_affected_json, source_url, retrieved_at, content_hash, needs_review
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id) DO UPDATE SET
                    document_type=excluded.document_type,
                    document_number=excluded.document_number,
                    title=excluded.title,
                    authority=excluded.authority,
                    jurisdiction=excluded.jurisdiction,
                    category=excluded.category,
                    issue_date=excluded.issue_date,
                    effective_from=excluded.effective_from,
                    effective_to=excluded.effective_to,
                    status=excluded.status,
                    amends_json=excluded.amends_json,
                    amended_by_json=excluded.amended_by_json,
                    sections_affected_json=excluded.sections_affected_json,
                    source_url=excluded.source_url,
                    retrieved_at=excluded.retrieved_at,
                    content_hash=excluded.content_hash,
                    needs_review=excluded.needs_review
                """,
                (
                    doc["document_id"],
                    doc["document_type"],
                    doc.get("document_number", ""),
                    doc["title"],
                    doc.get("authority", "CBIC"),
                    doc.get("jurisdiction", "Central"),
                    doc.get("category", "general"),
                    doc.get("issue_date"),
                    doc.get("effective_from", "unknown"),
                    doc.get("effective_to"),
                    doc.get("status", "in_force"),
                    json.dumps(doc.get("amends", [])),
                    json.dumps(doc.get("amended_by", [])),
                    json.dumps(doc.get("sections_affected", [])),
                    doc.get("source_url", ""),
                    doc.get("retrieved_at", ""),
                    doc.get("content_hash", ""),
                    int(bool(doc.get("needs_review") or doc.get("effective_from", "unknown") == "unknown")),
                ),
            )
            self._conn.commit()

    def upsert_legal_unit(self, unit: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO legal_units (
                    unit_id, document_id, parent_unit_id, unit_type, citation_key,
                    citation_display, act_or_instrument, heading, category,
                    effective_from, effective_to, status, sort_order, body_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(unit_id) DO UPDATE SET
                    document_id=excluded.document_id,
                    parent_unit_id=excluded.parent_unit_id,
                    unit_type=excluded.unit_type,
                    citation_key=excluded.citation_key,
                    citation_display=excluded.citation_display,
                    act_or_instrument=excluded.act_or_instrument,
                    heading=excluded.heading,
                    category=excluded.category,
                    effective_from=excluded.effective_from,
                    effective_to=excluded.effective_to,
                    status=excluded.status,
                    sort_order=excluded.sort_order,
                    body_text=excluded.body_text
                """,
                (
                    unit["unit_id"],
                    unit["document_id"],
                    unit.get("parent_unit_id"),
                    unit.get("unit_type", "section"),
                    normalize_citation_key(unit["citation_key"]),
                    unit["citation_display"],
                    unit.get("act_or_instrument", "CGST Act, 2017"),
                    unit.get("heading", ""),
                    unit.get("category", "general"),
                    unit.get("effective_from", "unknown"),
                    unit.get("effective_to"),
                    unit.get("status", "in_force"),
                    int(unit.get("sort_order", 0)),
                    unit["body_text"],
                ),
            )
            self._conn.commit()

    def add_companion_link(self, source_key: str, target_key: str, link_type: str, note: str = "") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO companion_links (source_citation_key, target_citation_key, link_type, note)
                VALUES (?, ?, ?, ?)
                """,
                (normalize_citation_key(source_key), normalize_citation_key(target_key), link_type, note),
            )
            self._conn.commit()

    def upsert_statutory_entry(
        self,
        canonical_key: str,
        instrument: str,
        citation_display: str,
        topic: str,
        status: str = "active",
        misuse_note: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO statutory_index
                    (canonical_key, instrument, citation_display, topic, status, misuse_note)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (normalize_citation_key(canonical_key), instrument, citation_display, topic, status, misuse_note),
            )
            self._conn.commit()

    def log_ingestion(
        self,
        document_id: str,
        source_url: str,
        content_hash: str,
        units_created: int,
        status: str,
        detail: str = "",
        logged_at: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO ingestion_log (document_id, source_url, content_hash, units_created, status, detail, logged_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (document_id, source_url, content_hash, units_created, status, detail, logged_at),
            )
            self._conn.commit()

    def seed_baseline_corpus(self) -> None:
        for doc in SEED_DOCUMENTS:
            self.upsert_document(doc)
        for unit in SEED_LEGAL_UNITS:
            self.upsert_legal_unit(unit)
        for src_k, tgt_k, ltype, note in SEED_COMPANION_LINKS:
            self.add_companion_link(src_k, tgt_k, ltype, note)
        for ckey, inst, disp, topic, status, note in SEED_STATUTORY_INDEX:
            self.upsert_statutory_entry(ckey, inst, disp, topic, status, note)

    def _temporal_sql_clause(self, tx_date: str | None) -> tuple[str, list[Any]]:
        if not tx_date:
            return "", []
        clause = (
            " AND (u.effective_from != 'unknown' AND u.effective_from <= ?) "
            " AND (u.effective_to IS NULL OR u.effective_to >= ?) "
        )
        return clause, [tx_date, tx_date]

    def _expand_related_units(self, unit_rows: list[sqlite3.Row], tx_date: str | None) -> list[sqlite3.Row]:
        """Expands matched legal units with child provisos/explanations, parent context, and companion links."""
        if not unit_rows:
            return []

        expanded: dict[str, sqlite3.Row] = {r["unit_id"]: r for r in unit_rows}
        temporal_sql, temporal_params = self._temporal_sql_clause(tx_date)

        with self._lock:
            # 1. Parent & sibling proviso/explanation expansion
            seed_ids = [r["unit_id"] for r in unit_rows]
            parent_ids = [r["parent_unit_id"] for r in unit_rows if r["parent_unit_id"]]
            for uid in seed_ids:
                children = self._conn.execute(
                    f"""
                    SELECT u.*, d.source_url, d.document_type, d.document_number, d.issue_date, d.authority, d.title AS doc_title
                    FROM legal_units u
                    JOIN documents d ON u.document_id = d.document_id
                    WHERE u.parent_unit_id = ? {temporal_sql}
                    ORDER BY u.sort_order ASC
                    """,
                    [uid, *temporal_params],
                ).fetchall()
                for ch in children:
                    expanded.setdefault(ch["unit_id"], ch)

            for pid in parent_ids:
                parent_row = self._conn.execute(
                    f"""
                    SELECT u.*, d.source_url, d.document_type, d.document_number, d.issue_date, d.authority, d.title AS doc_title
                    FROM legal_units u
                    JOIN documents d ON u.document_id = d.document_id
                    WHERE u.unit_id = ? {temporal_sql}
                    """,
                    [pid, *temporal_params],
                ).fetchone()
                if parent_row:
                    expanded.setdefault(parent_row["unit_id"], parent_row)

            # 2. Companion notification/circular expansion (e.g. 34/2023 -> 37/2023, 2(6) -> 12/2017 Entry 27)
            cit_keys = list({r["citation_key"] for r in expanded.values() if r["citation_key"]})
            for ckey in cit_keys:
                links = self._conn.execute(
                    "SELECT target_citation_key FROM companion_links WHERE source_citation_key = ?",
                    (ckey,),
                ).fetchall()
                for link in links:
                    comp_rows = self._conn.execute(
                        f"""
                        SELECT u.*, d.source_url, d.document_type, d.document_number, d.issue_date, d.authority, d.title AS doc_title
                        FROM legal_units u
                        JOIN documents d ON u.document_id = d.document_id
                        WHERE u.citation_key = ? {temporal_sql}
                        ORDER BY u.sort_order ASC
                        """,
                        [link["target_citation_key"], *temporal_params],
                    ).fetchall()
                    for cr in comp_rows:
                        expanded.setdefault(cr["unit_id"], cr)

        return list(expanded.values())

    def search(
        self,
        query: str,
        target_citations: list[str] | None = None,
        transaction_date: str | None = None,
        category: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Hybrid Tier 0 lookup: exact statutory identifier + FTS5 BM25 + temporal filter + proviso expansion."""
        iso_date = normalize_transaction_date(transaction_date)
        temporal_sql, temporal_params = self._temporal_sql_clause(iso_date)

        # Collect explicit citation targets from both target_citations and query text
        explicit_keys: list[str] = []
        for raw_c in target_citations or []:
            norm = normalize_citation_key(raw_c)
            if norm:
                explicit_keys.append(norm)
        for m in _CITATION_EXTRACT_RE.findall(query or ""):
            norm = normalize_citation_key(m)
            if norm and norm not in explicit_keys:
                explicit_keys.append(norm)

        matched_rows: list[sqlite3.Row] = []
        seen_ids: set[str] = set()

        with self._lock:
            # 1. Exact/prefix citation lookup
            for ckey in explicit_keys[:8]:
                rows = self._conn.execute(
                    f"""
                    SELECT u.*, d.source_url, d.document_type, d.document_number, d.issue_date, d.authority, d.title AS doc_title
                    FROM legal_units u
                    JOIN documents d ON u.document_id = d.document_id
                    WHERE (u.citation_key = ? OR u.citation_key LIKE ?) {temporal_sql}
                    ORDER BY u.sort_order ASC
                    LIMIT ?
                    """,
                    [ckey, f"{ckey}%", *temporal_params, limit],
                ).fetchall()
                for r in rows:
                    if r["unit_id"] not in seen_ids:
                        seen_ids.add(r["unit_id"])
                        matched_rows.append(r)

            # 2. FTS5 BM25 search across legal units
            fts_expr = _build_fts_query(f"{query} {' '.join(target_citations or [])}")
            if fts_expr:
                cat_sql = " AND u.category = ?" if category else ""
                cat_params = [category] if category else []
                fts_rows = self._conn.execute(
                    f"""
                    SELECT u.*, d.source_url, d.document_type, d.document_number, d.issue_date, d.authority, d.title AS doc_title,
                           bm25(legal_units_fts) AS rank_score
                    FROM legal_units_fts f
                    JOIN legal_units u ON u.unit_id = f.unit_id
                    JOIN documents d ON u.document_id = d.document_id
                    WHERE legal_units_fts MATCH ? {cat_sql} {temporal_sql}
                    ORDER BY rank_score ASC
                    LIMIT ?
                    """,
                    [fts_expr, *cat_params, *temporal_params, max(limit, 6)],
                ).fetchall()
                for r in fts_rows:
                    if r["unit_id"] not in seen_ids:
                        seen_ids.add(r["unit_id"])
                        matched_rows.append(r)

        expanded = self._expand_related_units(matched_rows[:limit], iso_date)
        results: list[dict[str, Any]] = []
        for r in expanded[: max(limit * 2, 8)]:
            results.append({
                "unit_id": r["unit_id"],
                "document_id": r["document_id"],
                "parent_unit_id": r["parent_unit_id"],
                "unit_type": r["unit_type"],
                "citation_key": r["citation_key"],
                "citation_display": r["citation_display"],
                "act_or_instrument": r["act_or_instrument"],
                "heading": r["heading"],
                "category": r["category"],
                "issue_date": r["issue_date"],
                "effective_from": r["effective_from"],
                "effective_to": r["effective_to"],
                "status": r["status"],
                "requires_date_review": (r["effective_from"] == "unknown"),
                "url": r["source_url"],
                "document_type": r["document_type"],
                "document_number": r["document_number"],
                "authority": r["authority"],
                "title": r["doc_title"],
                "body_text": r["body_text"],
            })
        return results

    def check_citation_existence(self, citation: str) -> dict[str, Any]:
        """Checks deterministically if a statutory reference exists in statutory_index or legal_units."""
        norm = normalize_citation_key(citation)
        if not norm:
            return {"exists": False, "canonical_key": "", "status": "empty", "misuse_note": ""}

        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM statutory_index
                WHERE canonical_key = ? OR canonical_key LIKE ?
                LIMIT 1
                """,
                (norm, f"{norm}%"),
            ).fetchone()
            if row:
                return {
                    "exists": row["status"] != "trap_misattribution" or bool(row["misuse_note"]),
                    "canonical_key": row["canonical_key"],
                    "instrument": row["instrument"],
                    "citation_display": row["citation_display"],
                    "topic": row["topic"],
                    "status": row["status"],
                    "misuse_note": row["misuse_note"],
                }

            unit_row = self._conn.execute(
                """
                SELECT citation_key, citation_display, act_or_instrument, status
                FROM legal_units
                WHERE citation_key = ? OR citation_key LIKE ?
                LIMIT 1
                """,
                (norm, f"{norm}%"),
            ).fetchone()
            if unit_row:
                return {
                    "exists": True,
                    "canonical_key": unit_row["citation_key"],
                    "instrument": unit_row["act_or_instrument"],
                    "citation_display": unit_row["citation_display"],
                    "topic": "",
                    "status": unit_row["status"],
                    "misuse_note": "",
                }

        return {"exists": False, "canonical_key": norm, "status": "unknown", "misuse_note": ""}


_store_singleton: KnowledgeStore | None = None
_singleton_lock = threading.Lock()


def get_knowledge_store(db_path: str | Path | None = None) -> KnowledgeStore:
    """Returns shared singleton KnowledgeStore (or a dedicated instance when db_path is passed)."""
    global _store_singleton
    if db_path is not None:
        return KnowledgeStore(db_path=db_path)
    with _singleton_lock:
        if _store_singleton is None:
            _store_singleton = KnowledgeStore(db_path=_DEFAULT_DB_PATH)
        return _store_singleton
