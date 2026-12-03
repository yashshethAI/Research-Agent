from __future__ import annotations

import json

import pytest

from backend.app.agents.nodes.retrieve_evidence import retrieve_evidence_node
from backend.app.agents.state import ResearchState
from backend.app.core.config import settings
from backend.app.tools.fetcher import FetchedDocument, safe_fetcher
from backend.app.tools.search.base import SearchResult
from backend.app.tools.search.searxng_adapter import SearXNGSearchAdapter
from backend.app.tools.source_validator import source_validator
from backend.app.tools.statute_index import index_lookup
from scripts.build_statute_index import build_statute_index


def test_index_lookup_matches_and_handles_missing_file(tmp_path):
    missing_path = tmp_path / "does_not_exist.json"
    assert index_lookup("What is Section 16(4)?", index_path=missing_path) == []

    index_file = tmp_path / "statute_index.json"
    index_file.write_text(
        json.dumps({
            "entries": [
                {
                    "act": "CGST Act, 2017",
                    "section_or_rule": "Section 16",
                    "text": "Section 16. (4) A registered person shall not be entitled to take ITC after 30th November.",
                    "source_url": "https://taxinformation.cbic.gov.in/sec16.html",
                    "fetched_at": "2026-12-03T00:00:00Z",
                    "sha256": "abc123",
                },
                {
                    "act": "CGST Rules, 2017",
                    "section_or_rule": "Rule 48(4)",
                    "text": "Rule 48(4) invoice with IRN.",
                    "source_url": "https://taxinformation.cbic.gov.in/rule48.html",
                    "fetched_at": "2026-12-03T00:00:00Z",
                    "sha256": "def456",
                },
            ],
            "missing": [],
        }),
        encoding="utf-8",
    )

    hits = index_lookup("Explain Section 16(4) and Rule 48(4)", index_path=index_file)
    assert len(hits) == 2
    assert hits[0]["section_or_rule"] == "Section 16"
    assert hits[1]["section_or_rule"] == "Rule 48(4)"
    assert index_lookup("General query with no section number", index_path=index_file) == []


@pytest.mark.asyncio
async def test_retrieve_evidence_skips_search_for_indexed_sections_and_falls_back_when_missing(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "MIN_OFFICIAL_SOURCES_SUFFICIENT", 1)

    search_calls: list[str] = []

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        search_calls.append(query)
        return [
            SearchResult(
                title="Rule 36(4) CBIC",
                url="https://taxinformation.cbic.gov.in/rule36.html",
                snippet="Rule 36(4) GSTR-2B matching",
                domain="taxinformation.cbic.gov.in",
                score=5.0,
            )
        ]

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Rule 36(4)</h1><p>Rule 36(4) restricts ITC to invoices in GSTR-2B.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="rule36hash",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(source_validator, "validate_url", lambda url, allow_unverified=False: (True, "ok"))
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    # 1. With missing statute_index.json -> behaves as before and calls search
    state_no_index = ResearchState(
        query="Explain Section 16(4) ITC limit",
        research_plan={"target_sections": ["Section 16(4)"]},
        search_queries=["Section 16(4) ITC limit"],
        search_tier="official",
    )
    await retrieve_evidence_node(state_no_index)
    assert len(search_calls) == 1

    # 2. With Section 16(4) present in statute_index.json -> search is NOT called when all sections are indexed
    search_calls.clear()
    index_file = tmp_path / "statute_index.json"
    index_file.write_text(
        json.dumps({
            "entries": [
                {
                    "act": "CGST Act, 2017",
                    "section_or_rule": "Section 16(4)",
                    "text": "Section 16(4): A registered person shall not be entitled to take input tax credit after the thirtieth day of November following the end of the financial year.",
                    "source_url": "https://taxinformation.cbic.gov.in/sec16.html",
                    "fetched_at": "2026-12-03T00:00:00Z",
                    "sha256": "idx-sec16",
                }
            ],
            "missing": [],
        }),
        encoding="utf-8",
    )

    out_indexed = await retrieve_evidence_node(state_no_index)
    assert search_calls == []
    assert len(out_indexed["evidence_records"]) == 1
    rec = out_indexed["evidence_records"][0]
    assert rec["fetch_status"] == "fetched"
    assert rec["source_tier"] == "official"
    assert rec["doc_type"] == "Statute Index"
    assert rec["verified"] is True

    # 3. Partially indexed (Section 16(4) indexed, Rule 36(4) missing) -> searches only for Rule 36(4)
    state_partial = ResearchState(
        query="Explain Section 16(4) and Rule 36(4)",
        research_plan={"target_sections": ["Section 16(4)", "Rule 36(4)"]},
        search_queries=["Section 16(4) time limit", "Rule 36(4) GSTR-2B"],
        search_tier="official",
    )
    out_partial = await retrieve_evidence_node(state_partial)
    assert len(search_calls) == 1
    assert "Rule 36(4)" in search_calls[0]
    assert "Section 16(4)" not in search_calls[0]
    assert any(r.get("doc_type") == "Statute Index" for r in out_partial["evidence_records"])
    assert any("rule36.html" in r.get("url", "") for r in out_partial["evidence_records"])


@pytest.mark.asyncio
async def test_build_statute_index_records_missing_without_fabricating(tmp_path, monkeypatch):
    seed_file = tmp_path / "seed.yaml"
    seed_file.write_text(
        (
            "entries:\n"
            "  - act: 'CGST Act, 2017'\n"
            "    section_or_rule: 'Section 16'\n"
            "    url: 'https://taxinformation.cbic.gov.in/sec16.html'\n"
            "  - act: 'CGST Act, 2017'\n"
            "    section_or_rule: 'Section 17'\n"
            "    url: ''\n"
        ),
        encoding="utf-8",
    )

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Section 16</h1><p>Section 16. Eligibility and conditions for taking ITC.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="h16",
            file_path="",
        )

    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)
    out_file = tmp_path / "statute_index.json"
    result = await build_statute_index(seed_file, out_file)

    assert len(result["entries"]) == 1
    assert result["entries"][0]["section_or_rule"] == "Section 16"
    assert "Eligibility and conditions" in result["entries"][0]["text"]
    assert len(result["entries"][0]["sha256"]) == 64
    assert len(result["missing"]) == 1
    assert result["missing"][0]["section_or_rule"] == "Section 17"
    assert out_file.exists()
