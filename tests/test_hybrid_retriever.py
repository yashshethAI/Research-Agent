from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from backend.app.knowledge.embeddings import EmbeddingClient
from backend.app.knowledge.hybrid_retriever import HybridRetriever, compute_rrf_score, parse_fy_window


def test_parse_fy_window():
    assert parse_fy_window("FY 2019-20") == (date(2019, 4, 1), date(2020, 3, 31))
    assert parse_fy_window("2024-2025") == (date(2024, 4, 1), date(2025, 3, 31))
    assert parse_fy_window("invalid") is None


def test_rrf_scoring_prioritizes_held_and_downranks_overruled():
    held_score = compute_rrf_score(lexical_rank=1, semantic_rank=2, role_weight=1.25, viability_status="affirmed")
    pet_score = compute_rrf_score(lexical_rank=1, semantic_rank=2, role_weight=0.70, viability_status="unverified")
    overruled_score = compute_rrf_score(lexical_rank=1, semantic_rank=2, role_weight=1.25, viability_status="overruled")

    assert held_score > pet_score
    assert overruled_score < held_score * 0.5


def test_embedding_client_url_normalization():
    c1 = EmbeddingClient({"EMBEDDING_BASE_URL": "http://localhost:11434/v1"})
    assert c1.endpoint_url == "http://localhost:11434/v1/embeddings"

    c2 = EmbeddingClient({"EMBEDDING_BASE_URL": "http://localhost:11434"})
    assert c2.endpoint_url == "http://localhost:11434/v1/embeddings"

    c3 = EmbeddingClient({"EMBEDDING_BASE_URL": "https://user:pass@example.com/v1/embeddings"})
    assert c3.endpoint_url == "https://example.com/v1/embeddings"
    assert c3.basic_auth_credentials == ("user", "pass")


@pytest.mark.asyncio
async def test_hybrid_retriever_formats_overruled_viability_alert(monkeypatch):
    fake_db = SimpleNamespace(is_configured=True)
    retriever = HybridRetriever(db=fake_db, embedder=EmbeddingClient({"EMBEDDING_BASE_URL": ""}))

    async def fake_search_parents(**kwargs):
        return [
            {
                "parent_id": "p-1",
                "title": "Old HC Ruling on Section 16(4)",
                "url": "https://gstat.gov.in/order-1",
                "domain": "gstat.gov.in",
                "source_tier": "official",
                "doc_type": "case_law",
                "section_or_rule": "Section 16(4)",
                "full_content": "Original dismissal of FY 2019-20 ITC claim.",
                "document_date": date(2023, 5, 10),
                "sha256_hash": "abc123",
                "canonical_key": "case-1",
                "chunk_role": "held",
                "viability_status": "overruled",
                "viability_notes": "Superseded by Section 16(5) via Finance (No. 2) Act, 2024",
                "rrf_score": 0.015,
            }
        ]

    monkeypatch.setattr(retriever, "search_parents", fake_search_parents)
    records = await retriever.retrieve_as_evidence_records(query="Section 16(4) FY 2019-20")
    assert len(records) == 1
    assert records[0]["source_id"] == "SRC-001"
    assert "PRECEDENT VIABILITY ALERT: OVERRULED" in records[0]["excerpt"]
    assert records[0]["verified"] is True
