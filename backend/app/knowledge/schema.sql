CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS legal_documents (
    doc_id UUID PRIMARY KEY,
    canonical_key TEXT UNIQUE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    domain TEXT NOT NULL,
    source_tier TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    act_name TEXT,
    notification_no TEXT,
    circular_no TEXT,
    document_date DATE,
    effective_date DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    sha256_hash TEXT NOT NULL,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS legal_parent_units (
    parent_id UUID PRIMARY KEY,
    doc_id UUID NOT NULL REFERENCES legal_documents(doc_id) ON DELETE CASCADE,
    unit_index INT NOT NULL,
    section_or_rule TEXT,
    heading TEXT,
    full_content TEXT NOT NULL,
    effective_date_note TEXT,
    valid_from DATE,
    valid_to DATE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS legal_chunks (
    chunk_id UUID PRIMARY KEY,
    doc_id UUID NOT NULL REFERENCES legal_documents(doc_id) ON DELETE CASCADE,
    parent_id UUID NOT NULL REFERENCES legal_parent_units(parent_id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    section_or_rule TEXT,
    chunk_role TEXT NOT NULL,
    valid_from DATE,
    valid_to DATE,
    content TEXT NOT NULL,
    retrieval_text TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(section_or_rule, '') || ' ' || retrieval_text)
    ) STORED,
    embedding vector(__EMBEDDING_DIM__)
);

CREATE INDEX IF NOT EXISTS idx_docs_sha256 ON legal_documents (sha256_hash);
CREATE INDEX IF NOT EXISTS idx_docs_type ON legal_documents (doc_type, is_active);
CREATE INDEX IF NOT EXISTS idx_parents_doc ON legal_parent_units (doc_id, unit_index);
CREATE INDEX IF NOT EXISTS idx_parents_section ON legal_parent_units (lower(section_or_rule));

CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON legal_chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS idx_chunks_trgm ON legal_chunks USING GIN (section_or_rule gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_hnsw ON legal_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_role_dates ON legal_chunks (chunk_role, valid_from, valid_to);
CREATE INDEX IF NOT EXISTS idx_chunks_parent ON legal_chunks (parent_id, chunk_index);

CREATE TABLE IF NOT EXISTS provision_links (
    link_id BIGSERIAL PRIMARY KEY,
    source_entity TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_entity TEXT NOT NULL,
    target_doc_id UUID REFERENCES legal_documents(doc_id) ON DELETE SET NULL,
    effective_date DATE,
    provenance_url TEXT,
    notes TEXT,
    CONSTRAINT uq_provision_link UNIQUE (source_entity, relation_type, target_entity)
);

CREATE INDEX IF NOT EXISTS idx_links_source ON provision_links (lower(source_entity));
CREATE INDEX IF NOT EXISTS idx_links_target ON provision_links (lower(target_entity));

CREATE TABLE IF NOT EXISTS case_viability (
    case_doc_id UUID PRIMARY KEY REFERENCES legal_documents(doc_id) ON DELETE CASCADE,
    court_level TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unverified',
    citing_doc_id UUID REFERENCES legal_documents(doc_id) ON DELETE SET NULL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS crawl_urls (
    url TEXT PRIMARY KEY,
    parent_url TEXT,
    domain TEXT NOT NULL,
    depth INT NOT NULL DEFAULT 0,
    doc_type_hint TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    http_status INT,
    sha256_hash TEXT,
    error_message TEXT,
    last_crawled_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_crawl_status ON crawl_urls (status, domain);
