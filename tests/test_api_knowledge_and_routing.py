from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from backend.app.agents.nodes.retrieve_evidence import retrieve_evidence_node
from backend.app.agents.state import ResearchState
from backend.app.core.config import settings
from backend.app.knowledge.db import knowledge_db
from backend.app.knowledge.hybrid_retriever import hybrid_retriever
from backend.app.knowledge.legal_graph import legal_graph
from backend.app.main import app
from backend.app.tools.search.searxng_adapter import SearXNGSearchAdapter

client = TestClient(app)


def test_knowledge_status_and_provision_endpoints(monkeypatch):
    async def mock_health():
        return False, "Mocked PG offline"

    async def mock_hub(section_id: str, limit: int = 25):
        return {
            "provision": section_id,
            "parent_units": [{"section_or_rule": "Section 16", "full_content": "Eligibility text"}],
            "links": [{"source_entity": "Section 16", "relation_type": "CLARIFIES", "target_entity": "Circular No. 237/31/2024-GST"}],
            "case_laws": [],
            "db_available": True,
        }

    monkeypatch.setattr(knowledge_db, "health_check", mock_health)
    monkeypatch.setattr(legal_graph, "get_provision_hub", mock_hub)

    status_resp = client.get("/api/v1/knowledge/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["reachable"] is False

    hub_resp = client.get("/api/v1/knowledge/provision/Section%2016")
    assert hub_resp.status_code == 200
    assert hub_resp.json()["provision"] == "Section 16"
    assert len(hub_resp.json()["links"]) == 1


@pytest.mark.asyncio
async def test_retrieve_evidence_short_circuits_on_sufficient_tier0_hybrid(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_HYBRID_CORPUS", True)
    monkeypatch.setattr(settings, "MIN_OFFICIAL_SOURCES_SUFFICIENT", 2)
    monkeypatch.setattr(knowledge_db, "_dsn", "postgresql://fake:fake@localhost:5433/fake")

    async def fake_local_records(**kwargs):
        return [
            {
                "source_id": "SRC-001",
                "title": "CGST Act Section 16(5)",
                "url": "https://taxinformation.cbic.gov.in/sec16",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "document_type": "bare_act",
                "section_or_rule": "Section 16(5)",
                "excerpt": (
                    "Section 16(5) of the CGST Act, 2017 inserted via Finance (No. 2) Act, 2024: "
                    "Notwithstanding anything contained in sub-section (4), in respect of an invoice or debit note "
                    "for supply of goods or services or both pertaining to the Financial Years 2017-18, 2018-19, "
                    "2019-20 and 2020-21, the registered person shall be entitled to take input tax credit in any "
                    "return under section 39 which is filed up to the thirtieth day of November, 2021."
                ),
                "document_date": "2024-09-27",
                "sha256_hash": "h1",
                "canonical_key": "statute:section:16",
                "verified": True,
            },
            {
                "source_id": "SRC-002",
                "title": "CBIC Circular No. 237/31/2024-GST",
                "url": "https://cbic.gov.in/circ-237",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "document_type": "circular",
                "section_or_rule": "Circular No. 237/31/2024-GST",
                "excerpt": (
                    "CBIC Circular No. 237/31/2024-GST clarifies the implementation of retrospective provisions "
                    "of sub-sections (5) and (6) of section 16 of the CGST Act, 2017, including special procedure "
                    "for rectification of adjudication orders under section 161 where ITC for FY 2020-21 was denied "
                    "solely due to filing GSTR-3B after the erstwhile due date up to 30th November 2021."
                ),
                "document_date": "2024-10-15",
                "sha256_hash": "h2",
                "canonical_key": "circ-237",
                "verified": True,
            },
        ]

    async def fake_expand(target_sections, limit=8):
        return {"linked_entities": ["Circular No. 237/31/2024-GST"], "links": [{"target_entity": "Circular No. 237/31/2024-GST"}]}

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("SearXNG should NOT be called when Tier 0 PG Hybrid is sufficient!")

    monkeypatch.setattr(hybrid_retriever, "retrieve_as_evidence_records", fake_local_records)
    monkeypatch.setattr(legal_graph, "expand_provision_context", fake_expand)
    monkeypatch.setattr(SearXNGSearchAdapter, "search", fail_if_called)

    state = ResearchState(
        conversation_id="c1",
        research_id="r1",
        query="Can ITC be claimed under Section 16(5) for FY 2020-21?",
        improved_query="Section 16(5) CGST Act ITC FY 2020-21 30th November 2021",
        research_plan={"target_sections": ["Section 16(5)"]},
        search_queries=["Section 16(5) CGST Act"],
    )
    out = await retrieve_evidence_node(state)
    assert out["search_tier"] == "local_pg_hybrid"
    assert "local_pg_hybrid" in out["attempted_tiers"]
    assert out["should_refine_search"] is False
    assert len(out["evidence_records"]) == 2
    assert len(out["graph_context"]["links"]) == 1
