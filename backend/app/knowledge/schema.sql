-- Versioned SQLite + FTS5 Primary GST Legal Corpus Schema

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    document_type TEXT NOT NULL,          -- ACT | RULE | NOTIFICATION | CIRCULAR | INSTRUCTION | JUDGMENT | FORM
    document_number TEXT DEFAULT '',
    title TEXT NOT NULL,
    authority TEXT NOT NULL,
    jurisdiction TEXT NOT NULL DEFAULT 'Central',
    category TEXT DEFAULT 'general',
    issue_date TEXT,                      -- YYYY-MM-DD or NULL
    effective_from TEXT DEFAULT 'unknown',-- YYYY-MM-DD or 'unknown' (never inferred from issue_date)
    effective_to TEXT,                    -- YYYY-MM-DD or NULL when still active
    status TEXT NOT NULL DEFAULT 'in_force', -- in_force | amended | omitted | superseded | unknown
    amends_json TEXT NOT NULL DEFAULT '[]',
    amended_by_json TEXT NOT NULL DEFAULT '[]',
    sections_affected_json TEXT NOT NULL DEFAULT '[]',
    source_url TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    needs_review INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS legal_units (
    unit_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    parent_unit_id TEXT,
    unit_type TEXT NOT NULL,              -- section | subsection | clause | proviso | explanation | rule | subrule | entry | para
    citation_key TEXT NOT NULL,           -- normalized lowercase key e.g. 'section 16(2) cgst'
    citation_display TEXT NOT NULL,       -- human display e.g. 'Section 16(2) CGST Act'
    act_or_instrument TEXT NOT NULL,
    heading TEXT DEFAULT '',
    category TEXT DEFAULT 'general',
    effective_from TEXT DEFAULT 'unknown',
    effective_to TEXT,
    status TEXT NOT NULL DEFAULT 'in_force',
    sort_order INTEGER NOT NULL DEFAULT 0,
    body_text TEXT NOT NULL,
    FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_legal_units_citation ON legal_units(citation_key);
CREATE INDEX IF NOT EXISTS idx_legal_units_parent ON legal_units(parent_unit_id);
CREATE INDEX IF NOT EXISTS idx_legal_units_dates ON legal_units(effective_from, effective_to, status);
CREATE INDEX IF NOT EXISTS idx_legal_units_category ON legal_units(category);

CREATE TABLE IF NOT EXISTS companion_links (
    source_citation_key TEXT NOT NULL,
    target_citation_key TEXT NOT NULL,
    link_type TEXT NOT NULL,              -- proviso | explanation | companion_notification | companion_circular | linked_rule
    note TEXT DEFAULT '',
    PRIMARY KEY (source_citation_key, target_citation_key, link_type)
);

CREATE TABLE IF NOT EXISTS statutory_index (
    canonical_key TEXT PRIMARY KEY,
    instrument TEXT NOT NULL,
    citation_display TEXT NOT NULL,
    topic TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', -- active | omitted | superseded | trap_misattribution
    misuse_note TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ingestion_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL,
    source_url TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    units_created INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,                 -- ingested | unchanged | failed | needs_review
    detail TEXT DEFAULT '',
    logged_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS legal_units_fts USING fts5(
    unit_id UNINDEXED,
    citation_key,
    citation_display,
    heading,
    body_text,
    tokenize = 'porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_legal_units_ai AFTER INSERT ON legal_units BEGIN
    INSERT INTO legal_units_fts(unit_id, citation_key, citation_display, heading, body_text)
    VALUES (new.unit_id, new.citation_key, new.citation_display, new.heading, new.body_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_legal_units_ad AFTER DELETE ON legal_units BEGIN
    DELETE FROM legal_units_fts WHERE unit_id = old.unit_id;
END;

CREATE TRIGGER IF NOT EXISTS trg_legal_units_au AFTER UPDATE ON legal_units BEGIN
    DELETE FROM legal_units_fts WHERE unit_id = old.unit_id;
    INSERT INTO legal_units_fts(unit_id, citation_key, citation_display, heading, body_text)
    VALUES (new.unit_id, new.citation_key, new.citation_display, new.heading, new.body_text);
END;
