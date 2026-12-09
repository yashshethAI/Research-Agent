from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.app.agents.graph import (
    gst_research_graph,
    route_after_retrieval,
    route_after_understanding,
)
from backend.app.agents.nodes.synthesize_answer import synthesize_answer_node
from backend.app.agents.nodes.understand_query import understand_query_node
from backend.app.agents.nodes.validate_citations import validate_citations_node
from backend.app.agents.state import ResearchState
from backend.app.llm.factory import llm_factory, research_llm_factory


def test_routing_after_understanding():
    state1 = ResearchState(needs_clarification=True)
    assert route_after_understanding(state1) == "retrieve"

    state2 = ResearchState(llm_unconfigured_guidance="Setup required")
    assert route_after_understanding(state2) == "unconfigured"

    state3 = ResearchState(needs_clarification=False, llm_unconfigured_guidance=None)
    assert route_after_understanding(state3) == "retrieve"


def test_routing_after_retrieval():
    state1 = ResearchState(should_refine_search=True)
    assert route_after_retrieval(state1) == "escalate_tier"

    state2 = ResearchState(should_refine_search=False)
    assert route_after_retrieval(state2) == "synthesize"


@pytest.mark.asyncio
async def test_understand_query_strips_think_tags_and_skips_clarification(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    class _FakeLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    "<think>User did not mention filing date for FY 2019-20.</think>\n"
                    '{"gst_topics": ["Input Tax Credit", "Section 16(4)"], '
                    '"financial_year": "FY 2019-20", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 16(4)", "Section 16(5)"], '
                    '"needs_clarification": true, '
                    '"clarification_question": "- Did you file GSTR-3B on or before 30 Nov 2021?", '
                    '"missing_facts": ["GSTR-3B filing date"], '
                    '"search_queries": ["Section 16(5) CGST Act site:cbic.gov.in"], '
                    '"time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _FakeLLM())

    state = ResearchState(
        conversation_id="conv-clarify-test",
        research_id="res-clarify-test",
        query="Is my ITC for FY 2019-20 valid?",
    )
    out = await understand_query_node(state)
    assert out["needs_clarification"] is False
    assert out["clarification_prompt"] is None
    assert out["missing_facts"] == ["GSTR-3B filing date"]
    # site: token stripped deterministically and search queries preserved
    assert len(out["search_queries"]) >= 1
    assert all("site:" not in q for q in out["search_queries"])
    assert out["execution_trace"][0]["node"] == "understand_query"


@pytest.mark.asyncio
async def test_understand_query_records_node_error_on_malformed_json(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    class _BadJsonLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(content="Here is my analysis without JSON")

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _BadJsonLLM())

    state = ResearchState(
        conversation_id="conv-badjson-test",
        research_id="res-badjson-test",
        query="What is Section 16(4) ITC limit?",
    )
    out = await understand_query_node(state)
    assert out["needs_clarification"] is False
    assert len(out["search_queries"]) >= 1
    assert any(err["substep"] == "json_parse" for err in out["node_errors"])


@pytest.mark.asyncio
async def test_validate_citations_resolves_src_ids_and_audits_ungrounded_claims():
    state = ResearchState(
        query="Explain Section 16(5) retrospective ITC relief",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Circular No. 211/5/2024-GST",
                "url": "https://www.cbic.gov.in/circular-211.pdf",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 16(5)",
                "excerpt": "Circular No. 211/5/2024 clarifies Section 16(5) retrospective relief.",
                "verified": True,
            }
        ],
        final_report=(
            "- [PERMITTED] Under [Section 16(5)](SRC-001) and [Circular 211/5/2024](SRC-001).\n"
            "- See also [Fake Blog](https://hallucinated.example/fake) and Circular No. 999/99/2025-GST."
        ),
    )

    out = await validate_citations_node(state)
    report = out["final_report"]
    validation = out["citation_validation"]

    assert "https://www.cbic.gov.in/circular-211.pdf" in report
    assert "https://hallucinated.example/fake" not in report
    assert validation["links_resolved"] == 2
    assert validation["links_stripped"] == 1
    assert any("999/99/2025" in c for c in validation["unverified_claims"])


@pytest.mark.asyncio
async def test_validate_citations_resolves_bare_and_parenthetical_src_refs():
    state = ResearchState(
        query="DRC-01A procedure under Rule 142",
        evidence_records=[
            {
                "source_id": "SRC-002",
                "title": "Circular 185/17/2022-GST",
                "url": "https://gstcouncil.gov.in/cir-185.pdf",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 73",
                "excerpt": "Section 73(2) timeline.",
                "verified": True,
            },
            {
                "source_id": "SRC-004",
                "title": "Rule 142",
                "url": "https://taxinformation.cbic.gov.in/rule142.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Rule 142",
                "excerpt": "Part B of FORM GST DRC-01A.",
                "verified": True,
            },
        ],
        final_report="**No** — DRC-01A procedure applies.\n- Timeline applies (SRC-002).\n- Reply via DRC-01A [SRC-004], [SRC-002, SRC-004], or [Section 143](SRC-002, SRC-004).",
    )

    out = await validate_citations_node(state)
    report = out["final_report"]
    assert "**No** — DRC-01A procedure applies." in report
    assert "([SRC-002](https://gstcouncil.gov.in/cir-185.pdf))" in report
    assert "[SRC-004](https://taxinformation.cbic.gov.in/rule142.html)" in report
    assert "Section 143 ([SRC-002](https://gstcouncil.gov.in/cir-185.pdf), [SRC-004](https://taxinformation.cbic.gov.in/rule142.html))" in report
    assert out["citation_validation"]["links_resolved"] == 6


@pytest.mark.asyncio
async def test_validate_citations_adds_secondary_tier_disclosure_when_official_missing():
    state = ResearchState(
        query="Is GSTR-9 mandatory for 1.75 crore turnover?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Taxmann GSTR-9 Guide",
                "url": "https://www.taxmann.com/post/blog/gstr-9",
                "authority": "Taxmann",
                "source_tier": "verified_secondary",
                "fetch_status": "fetched",
                "section_or_rule": "Section 44",
                "excerpt": "Annual return threshold guidance.",
                "verified": True,
            }
        ],
        final_report="**No** [NOT PERMITTED]\n\n**Why No**\n- Exempt under [Section 44](SRC-001).",
    )
    out = await validate_citations_node(state)
    assert "Primary official portals did not return matching extracts" in out["final_report"]


@pytest.mark.asyncio
async def test_understand_query_keeps_followup_context_and_ignores_extra_clarify_fields(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)
    captured_prompts: list[str] = []

    class _LoopingClarifyLLM:
        async def ainvoke(self, messages):
            captured_prompts.append(messages[1].content)
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Motor Vehicle ITC"], '
                    '"financial_year": "FY 2026-27", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 17(5)", "Notification No. 12/2026"], '
                    '"needs_clarification": true, '
                    '"clarification_question": "Ask again?", '
                    '"missing_facts": ["Extra detail"], '
                    '"search_queries": ["Section 17(5) goods transport truck ITC repair insurance"], '
                    '"time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _LoopingClarifyLLM())

    history = [
        {"role": "user", "content": "Old FY 2017-18 textile refund question", "metadata": {}},
        {"role": "assistant", "content": "Old textile refund answer", "metadata": {"needs_clarification": False}},
        {"role": "user", "content": "Can my client claim ITC on motor vehicle repair and insurance?", "metadata": {}},
        {"role": "assistant", "content": "ITC on goods transport vehicles is generally eligible.", "metadata": {"needs_clarification": False}},
    ]
    state = ResearchState(
        conversation_id="conv-followup",
        research_id="res-followup",
        query="What if it is a goods transport truck for business deliveries?",
        messages=history,
    )
    out = await understand_query_node(state)
    # Clarification gate disabled even if mock LLM emits extra clarification fields
    assert out["needs_clarification"] is False
    assert out["clarification_prompt"] is None
    assert out["missing_facts"] == ["Extra detail"]
    # Short/follow-up query receives recent exchange context
    assert "motor vehicle repair and insurance" in captured_prompts[0]
    assert "goods transport truck" in out["extracted_facts"]["effective_query"]
    # Hallucinated Notification No. 12/2026 stripped from target_sections
    assert "Notification No. 12/2026" not in out["research_plan"]["target_sections"]


@pytest.mark.asyncio
async def test_synthesize_answer_blocks_llm_hallucination_on_zero_evidence(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)

    def _should_not_be_called(max_tokens=None):
        raise AssertionError("LLM must not be called when evidence_records is empty")

    monkeypatch.setattr(llm_factory, "get_chat_model", _should_not_be_called)

    state = ResearchState(
        query="Is GST payable on corporate guarantee under Rule 28(2)?",
        evidence_records=[],
        attempted_tiers=["official", "verified_secondary"],
        node_errors=[
            {
                "node": "retrieve_evidence",
                "substep": "search",
                "target": "corporate guarantee",
                "error_type": "SearchEngineRateLimitError",
                "detail": "SearXNG upstream engines blocked/rate-limited (duckduckgo: CAPTCHA)",
            }
        ],
    )
    out = await synthesize_answer_node(state)
    assert "[FURTHER VERIFICATION REQUIRED]" in out["final_report"]
    assert "CAPTCHA" in out["final_report"]


@pytest.mark.asyncio
async def test_graph_execution_unconfigured_llm(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: False)
    state = ResearchState(
        conversation_id="conv-unconfig-test",
        research_id="res-unconfig-test",
        query="What is the place of supply for freight forwarding?",
        user_role="Professional",
    )

    result = await gst_research_graph.ainvoke(state)
    result_dict = result if isinstance(result, dict) else result.model_dump()

    assert "INFERENCE SETUP REQUIRED" in result_dict.get("final_report", "")
    assert result_dict.get("persisted") is True
    assert len(result_dict.get("execution_trace", [])) >= 3


@pytest.mark.asyncio
async def test_synthesize_answer_caps_prompt_evidence_budget(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    captured_prompts: list[str] = []

    class _StreamingAnswerLLM:
        async def astream(self, messages):
            captured_prompts.append(messages[1].content)
            yield SimpleNamespace(content="- [PERMITTED] Exempt under [SRC-001].")

    monkeypatch.setattr(llm_factory, "get_chat_model", lambda max_tokens=None: _StreamingAnswerLLM())

    oversized_records = [
        {
            "source_id": f"SRC-00{i}",
            "title": f"CBIC Source {i}",
            "url": f"https://www.cbic.gov.in/doc-{i}.pdf",
            "authority": "CBIC",
            "source_tier": "official",
            "fetch_status": "fetched",
            "section_or_rule": "Section 22",
            "excerpt": "X" * 2200,
            "verified": True,
        }
        for i in range(1, 6)
    ]
    state = ResearchState(
        query="Is GST registration mandatory for Rs 18 lakh turnover in Gujarat?",
        evidence_records=oversized_records,
    )
    out = await synthesize_answer_node(state)
    assert "[PERMITTED]" in out["final_report"]
    assert len(captured_prompts) == 1
    assert 7500 <= captured_prompts[0].count("X") <= 8500


@pytest.mark.asyncio
async def test_synthesize_answer_retries_with_none_on_empty_reasoning_output(monkeypatch):
    from backend.app.core.config import settings

    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "LLM_REASONING_EFFORT", "low")
    calls: list[str | None] = []

    class _EmptyReasoningLLM:
        async def astream(self, messages):
            yield SimpleNamespace(content="", additional_kwargs={"reasoning_content": "thinking..."})

    class _DirectAnswerLLM:
        async def astream(self, messages):
            yield SimpleNamespace(content="- [PERMITTED] Covered under [SRC-001].")

    def fake_get_chat_model(max_tokens=None, reasoning_effort=None):
        calls.append(reasoning_effort)
        if reasoning_effort == "none":
            return _DirectAnswerLLM()
        return _EmptyReasoningLLM()

    monkeypatch.setattr(llm_factory, "get_chat_model", fake_get_chat_model)

    state = ResearchState(
        query="Is e-invoicing applicable?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "CBIC Rule 48(4)",
                "url": "https://www.cbic.gov.in/rule48.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Rule 48(4)",
                "excerpt": "E-invoicing threshold rules.",
                "verified": True,
            }
        ],
    )

    out = await synthesize_answer_node(state)
    assert calls == [None, "none"]
    assert "[PERMITTED]" in out["final_report"]

    # If even fallback returns empty, returns explicit error report instead of blank string
    monkeypatch.setattr(llm_factory, "get_chat_model", lambda max_tokens=None, reasoning_effort=None: _EmptyReasoningLLM())
    err_out = await synthesize_answer_node(state)
    assert "Error Generating GST Advisory" in err_out["final_report"]
    assert any(e["node"] == "synthesize_answer" for e in err_out["node_errors"])


@pytest.mark.asyncio
async def test_validate_citations_resolves_label_comma_src_format():
    state = ResearchState(
        query="Can ITC be claimed on motor vehicles?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Section 17 CGST Act",
                "url": "https://taxinformation.cbic.gov.in/section17.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 17(5)",
                "excerpt": "Section 17(5)(a) motor vehicles seating capacity not more than thirteen persons.",
                "sha256_hash": "hash-s17",
                "verified": True,
            },
            {
                "source_id": "SRC-002",
                "title": "Taxmann Guide",
                "url": "https://www.taxmann.com/post/blog/sec17",
                "authority": "Taxmann",
                "source_tier": "verified_secondary",
                "fetch_status": "fetched",
                "section_or_rule": "Section 17(5)(ab)",
                "excerpt": "General insurance and servicing rules.",
                "sha256_hash": "hash-tm",
                "verified": True,
            },
        ],
        final_report=(
            "**Conditional (Yes, subject to conditions)** [PERMITTED SUBJECT TO CONDITIONS]\n\n"
            "**Why Yes**\n- Approved seating > 13 persons [Section 17(5)(a), SRC-001].\n"
            "**Why No**\n- General insurance blocked otherwise [Section 17(5)(ab), SRC-001, SRC-002]."
        ),
    )

    out = await validate_citations_node(state)
    report = out["final_report"]
    assert "[Section 17(5)(a)](https://taxinformation.cbic.gov.in/section17.html)" in report
    assert "Section 17(5)(ab) ([SRC-001](https://taxinformation.cbic.gov.in/section17.html), [SRC-002](https://www.taxmann.com/post/blog/sec17))" in report
    assert out["citation_validation"]["links_resolved"] == 3
    assert out["citation_validation"]["confidence_score"] >= 50


@pytest.mark.asyncio
async def test_validate_citations_accepts_plain_yes_no_without_tags():
    state = ResearchState(
        query="Is GST registration mandatory for every business?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Section 24",
                "url": "https://taxinformation.cbic.gov.in/section24.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 24",
                "excerpt": "Compulsory registration categories.",
                "sha256_hash": "hash-s24",
                "verified": True,
            }
        ],
        final_report=(
            "**No** — registration is not mandatory solely because business exists; compulsory registration applies only under specified categories.\n\n"
            "- Compulsory registration under [Section 24](SRC-001) applies only to specified categories."
        ),
    )
    out = await validate_citations_node(state)
    assert out["citation_validation"]["validation_status"] == "Passed"
    assert out["citation_validation"]["unverified_claims"] == []
    assert out["citation_validation"]["links_resolved"] == 1


@pytest.mark.asyncio
async def test_validate_citations_catches_anchor_mismatch_leaked_headers_and_unretrieved_sections():
    state = ResearchState(
        query="What is CGST registration threshold under Notification 10/2023?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "IGST Section 13",
                "url": "https://taxinformation.cbic.gov.in/igst13.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 13",
                "excerpt": "Section 13 of IGST Act applies to cross-border place of supply.",
                "sha256_hash": "hash-igst13",
                "verified": True,
            }
        ],
        final_report=(
            "Retrieved Legal Evidence (5 Sources)\n\n"
            "- Threshold applies under [CGST Section 22](SRC-001) and s.7(1)(d) with Notification 10/2023."
        ),
    )
    out = await validate_citations_node(state)
    report = out["final_report"]
    # Leaked UI header stripped
    assert "Retrieved Legal Evidence (5 Sources)" not in report
    # Mismatched IGST link stripped from CGST Section 22 anchor
    assert "igst13.html" not in report
    assert "source mismatch" in report
    # state.query did not shield unretrieved Notification 10/2023 or fabricated s.7(1)(d)
    claims = " | ".join(out["citation_validation"]["unverified_claims"])
    assert "Anchor-source mismatch" in claims
    assert "Section 7(1)(d)" in claims
    assert "Notification No. 10/2023" in claims


@pytest.mark.asyncio
async def test_synthesize_answer_injects_allowed_provisions_and_handles_length_cutoff(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "LLM_REASONING_EFFORT", "low")
    captured_prompts: list[str] = []

    class _CutoffThenCompleteLLM:
        def __init__(self, truncated: bool):
            self.truncated = truncated

        async def astream(self, messages):
            captured_prompts.append(messages[1].content)
            yield SimpleNamespace(
                content="Partial text" if self.truncated else "**No** — blocked under Section 17(5)(h) [SRC-001].",
                response_metadata={"finish_reason": "length" if self.truncated else "stop"},
            )

    monkeypatch.setattr(
        llm_factory,
        "get_chat_model",
        lambda max_tokens=None, reasoning_effort=None: _CutoffThenCompleteLLM(truncated=(reasoning_effort != "none")),
    )
    state = ResearchState(
        query="Is my client's FY 2019-20 ITC valid?",
        missing_facts=["GSTR-3B filing date"],
        assumptions=["Regular Registered Taxable Person"],
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Section 17",
                "url": "https://taxinformation.cbic.gov.in/sec17.html",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 17(5)(h)",
                "excerpt": "Section 17(5)(h) blocks ITC on goods disposed of by way of free samples.",
            }
        ],
    )
    out = await synthesize_answer_node(state)
    assert "Allowed Provisions in Retrieved Evidence" in captured_prompts[0]
    assert "Section 17(5)(h)" in captured_prompts[0]
    assert "Under-Specified Prompt: true" in captured_prompts[0]
    assert "GSTR-3B filing date" in captured_prompts[0]
    assert "blocked under Section 17(5)(h)" in out["final_report"]


@pytest.mark.asyncio
async def test_verify_answer_deterministic_unretrieved_repair_and_rescue_flag(monkeypatch):
    from backend.app.agents.nodes.verify_answer import verify_answer_node
    from backend.app.core.config import settings

    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "ENABLE_ANSWER_VERIFICATION", "risk_only")

    records = [
        {
            "source_id": "SRC-001",
            "title": "Section 16",
            "url": "https://taxinformation.cbic.gov.in/sec16.html",
            "source_tier": "official",
            "fetch_status": "fetched",
            "section_or_rule": "Section 16(4)",
            "excerpt": "Section 16(4) specifies the annual return filing cutoff.",
        }
    ]
    draft = "- Valid under Section 16(5) [SRC-001]."

    # 1. With VERIFY_TARGETED_RESCUE=True on attempt 0, routes to 1-hop rescue
    monkeypatch.setattr(settings, "VERIFY_TARGETED_RESCUE", True)
    rescue_out = await verify_answer_node(
        ResearchState(query="FY 2019-20 ITC?", evidence_records=records, final_report=draft)
    )
    assert rescue_out["verification_retrieval_attempts"] == 1
    assert rescue_out["verification_result"]["status"] == "RESCUE_RETRIEVAL"
    assert any("16(5)" in q for q in rescue_out["verification_followup_queries"])

    # 2. With VERIFY_TARGETED_RESCUE=False, even if Call #3 misses it, deterministic FAIL triggers repair
    monkeypatch.setattr(settings, "VERIFY_TARGETED_RESCUE", False)
    monkeypatch.setattr(settings, "VERIFY_AUTO_REPAIR", True)

    class _BlindPassLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(content='{"status": "PASS", "issues": []}')

    class _RepairLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(content="- Cannot confirm retrospective relief: not found in retrieved evidence.")

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda **kw: _BlindPassLLM())
    monkeypatch.setattr(llm_factory, "get_chat_model", lambda **kw: _RepairLLM())

    repaired_out = await verify_answer_node(
        ResearchState(query="FY 2019-20 ITC?", evidence_records=records, final_report=draft)
    )
    assert repaired_out["verification_result"]["status"] == "FAIL"
    assert repaired_out["verification_result"]["repaired"] is True
    assert "not found in retrieved evidence" in repaired_out["final_report"]


@pytest.mark.asyncio
async def test_verify_answer_risk_gate_and_fail_banner(monkeypatch):
    from backend.app.agents.nodes.verify_answer import verify_answer_node
    from backend.app.core.config import settings

    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    # 1. Low-risk clean query skips Call #3 under risk_only mode
    monkeypatch.setattr(settings, "ENABLE_ANSWER_VERIFICATION", "risk_only")

    def _should_not_run(*args, **kwargs):
        raise AssertionError("Verifier LLM must not run for low-risk answers")

    monkeypatch.setattr(research_llm_factory, "get_chat_model", _should_not_run)
    low_risk_state = ResearchState(
        query="What is CGST?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Section 9",
                "url": "https://taxinformation.cbic.gov.in/sec9.html",
                "source_tier": "official",
                "fetch_status": "fetched",
                "excerpt": "Central tax is levied on intra-State supplies of goods or services.",
            }
        ],
        final_report="- **CGST** is levied on intra-State supplies [SRC-001].",
    )
    low_out = await verify_answer_node(low_risk_state)
    assert low_out["verification_result"]["status"] == "SKIPPED_LOW_RISK"

    # 2. High-risk query (footnote cue + date claim) triggers Call #3 and appends alert on FAIL
    class _AuditFailLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"status": "FAIL", "issues": [{"claim": "month of September", '
                    '"severity": "CRITICAL", "source_id": "SRC-001", '
                    '"correction": "Finance Act 2022 substituted 30th November."}]}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None, reasoning_effort=None: _AuditFailLLM())
    monkeypatch.setattr(settings, "VERIFY_AUTO_REPAIR", False)

    high_risk_state = ResearchState(
        query="What is Section 16(4) ITC time limit?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Section 16",
                "url": "https://taxinformation.cbic.gov.in/sec16.html",
                "source_tier": "official",
                "fetch_status": "fetched",
                "excerpt": "Substituted w.e.f. 1st October 2022 for 'month of September'. Thirtieth day of November applies.",
            }
        ],
        final_report="- Time limit is due date for September return [SRC-001].",
    )
    fail_out = await verify_answer_node(high_risk_state)
    assert fail_out["verification_result"]["status"] == "FAIL"
    assert "Verification Audit Alert" in fail_out["final_report"]
    assert "30th November" in fail_out["final_report"]


@pytest.mark.asyncio
async def test_understand_query_injects_sections_and_widens_followup_context(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)
    captured_prompts: list[str] = []

    class _FollowupPlannerLLM:
        async def ainvoke(self, messages):
            captured_prompts.append(messages[1].content)
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Motor Vehicle ITC"], "financial_year": "FY 2026-27", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 17(5)(a)"], "needs_clarification": false, '
                    '"clarification_question": "", "missing_facts": [], '
                    '"search_queries": ["motor vehicle bus ITC seating capacity"], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _FollowupPlannerLLM())
    history = [
        {"role": "user", "content": "Can ITC be claimed on a 7-seater SUV?", "metadata": {}},
        {"role": "assistant", "content": "No, blocked under Section 17(5)(a).", "metadata": {"needs_clarification": False}},
    ]
    state = ResearchState(
        query="What if it is a 15-seater bus used for employee transport?",
        messages=history,
    )
    out = await understand_query_node(state)
    # 11-word follow-up preserves prior exchange context
    assert "7-seater SUV" in captured_prompts[0]
    # Target section injected into search queries when omitted by planner
    assert any("Section 17(5)(a)" in q for q in out["search_queries"])

    # Also verify threshold/notification query injection for turnover questions
    class _ThresholdPlannerLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["E-invoicing"], "financial_year": "FY 2026-27", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Rule 48(4)"], "needs_clarification": false, '
                    '"clarification_question": "", "missing_facts": [], '
                    '"search_queries": ["e-invoicing applicability turnover"], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _ThresholdPlannerLLM())
    thresh_out = await understand_query_node(
        ResearchState(query="A company has an aggregate turnover of 7 crore. Is e-invoicing mandatory?")
    )
    assert any("Rule 48(4)" in q for q in thresh_out["search_queries"])
    assert any("notification" in q.lower() for q in thresh_out["search_queries"])


@pytest.mark.asyncio
async def test_understand_query_isolates_unrelated_new_question(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)
    captured_prompts: list[str] = []

    class _TopicSwitchLLM:
        async def ainvoke(self, messages):
            captured_prompts.append(messages[1].content)
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Interest & Penalty", "Section 50"], "financial_year": "FY 2026-27", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 50", "Section 74"], '
                    '"search_queries": ["GST collected not deposited Section 50 74 consequences"], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _TopicSwitchLLM())

    history = [
        {"role": "user", "content": "A company purchases machinery worth ₹10 lakh plus 18% GST. What is the eligible ITC?", "metadata": {}},
        {
            "role": "assistant",
            "content": "### Clarification Needed Before Final GST Advisory\n\n- Is the machinery used for taxable or exempt supplies?",
            "metadata": {"needs_clarification": True},
        },
    ]
    state = ResearchState(
        query="A taxpayer collects ₹1 lakh GST but does not deposit it with the government. What are the consequences?",
        messages=history,
    )
    out = await understand_query_node(state)
    # Must NOT merge unrelated machinery query even if prior message had legacy clarification metadata
    assert "machinery" not in out["extracted_facts"]["effective_query"].lower()
    active_ctx_section = captured_prompts[0].split("Active Conversation Context:")[1]
    assert "machinery" not in active_ctx_section.lower()
    assert "independent new gst query" in active_ctx_section.lower()
    assert "collects ₹1 lakh GST" in out["extracted_facts"]["effective_query"]


@pytest.mark.asyncio
async def test_understand_query_always_produces_search_queries(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    class _EmptyQueriesClarifyLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Input Tax Credit"], "financial_year": "FY 2019-20", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 16(4)"], "needs_clarification": true, '
                    '"clarification_question": "When was GSTR-3B filed?", "missing_facts": ["GSTR-3B filing date"], '
                    '"search_queries": [], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _EmptyQueriesClarifyLLM())
    out = await understand_query_node(ResearchState(query="Is FY 2019-20 ITC valid?"))
    assert out["needs_clarification"] is False
    assert out["clarification_prompt"] is None
    assert out["missing_facts"] == ["GSTR-3B filing date"]
    assert len(out["search_queries"]) >= 1


@pytest.mark.asyncio
async def test_validate_citations_adds_snippet_notice_without_tag_mutation():
    state = ResearchState(
        query="Is GST payable under Reverse Charge on salary paid to a Whole-Time Director under Section 192?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Circular 140/10/2020-GST",
                "url": "https://www.cbic.gov.in/circular-140.pdf",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "snippet_only",
                "section_or_rule": "Schedule III",
                "excerpt": "Director salary with TDS under Section 192 falls under Schedule III.",
                "verified": False,
            }
        ],
        final_report="**No** — RCM does not apply to whole-time director salary subject to TDS under Section 192.\n\n- Excluded under Schedule III [SRC-001].",
    )
    out = await validate_citations_node(state)
    assert out["final_report"].startswith("**No** — RCM does not apply")
    assert "[NOT APPLICABLE]" not in out["final_report"]
    assert "relies on search snippets" in out["final_report"]


def test_heuristic_fallback_targets_case_law_for_rule_86a_negative_blocking():
    from backend.app.agents.nodes.understand_query import _heuristic_fallback

    plan = _heuristic_fallback(
        "Can an officer block an Electronic Credit Ledger in excess of available ITC balance (negative blocking) under Rule 86A?",
        "FY 2026-27",
    )
    assert any("high court" in q.lower() or "supreme court" in q.lower() for q in plan.search_queries)


def test_resolve_doc_tier_preserves_secondary_tier_during_official_pass():
    from backend.app.agents.nodes.retrieve_evidence import _resolve_doc_tier

    assert _resolve_doc_tier("https://www.taxmann.com/post/blog/rule-86a", "official") == "verified_secondary"
    assert _resolve_doc_tier("https://indiankanoon.org/doc/12345/", "official") == "verified_secondary"
    assert _resolve_doc_tier("https://taxinformation.cbic.gov.in/rule86a.html", "official") == "official"


@pytest.mark.asyncio
async def test_understand_query_caps_runaway_target_sections(monkeypatch):
    import json

    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    fabricated = ["CGST Rule 46A", "CGST Rule 46A"] + [f"CGST Rule 46{chr(65 + i)}" for i in range(26)]

    class _RunawayTargetsLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "gst_topics": ["E-Invoicing"],
                        "financial_year": "FY 2026-27",
                        "taxpayer_type": "Regular Registered Taxable Person",
                        "target_sections": fabricated,
                        "needs_clarification": False,
                        "clarification_question": "",
                        "missing_facts": [],
                        "search_queries": ["e-invoicing turnover threshold FY 2026-27"],
                        "time_range": None,
                    }
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _RunawayTargetsLLM())
    out = await understand_query_node(ResearchState(query="Is e-invoicing mandatory for 6 crore turnover?"))
    targets = out["research_plan"]["target_sections"]
    assert len(targets) == 6
    assert len(set(targets)) == 6


@pytest.mark.asyncio
async def test_understand_query_falls_back_on_wall_clock_timeout(monkeypatch):
    import asyncio

    import backend.app.agents.nodes.understand_query as uq_mod

    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(uq_mod, "_CALL1_MAX_WALL_CLOCK_S", 0.05)

    class _SlowPlannerLLM:
        async def astream(self, messages):
            await asyncio.sleep(0.5)
            yield SimpleNamespace(content="{}")

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _SlowPlannerLLM())
    out = await understand_query_node(ResearchState(query="Is e-invoicing mandatory under Rule 48(4)?"))
    assert len(out["search_queries"]) >= 1
    assert any(err["substep"] == "llm_call" for err in out["node_errors"])


@pytest.mark.asyncio
async def test_validate_citations_links_bold_unbracketed_src_and_dedupes_verify_alert():
    state = ResearchState(
        query="What is composite supply?",
        evidence_records=[
            {
                "source_id": "SRC-004",
                "title": "Section 2 (30) in The Central Goods and Services Tax Act, 2017",
                "url": "https://indiankanoon.org/doc/182505906/",
                "authority": "Indian Kanoon",
                "source_tier": "verified_secondary",
                "fetch_status": "snippet_only",
                "section_or_rule": "Section 2",
                "excerpt": 'Section 2 (30) (30) "composite supply" means a supply...',
                "verified": False,
            }
        ],
        final_report=(
            "- Defined under Section 2(30) and interpreted in **SRC-004**; also see Section 99.\n\n"
            "---\n> **Verification Audit Alert**: Cross-check flagged potential discrepancy against retrieved sources:\n"
            "> - **Claim**: Cited Section 99 → **Correction**: Section 99 is absent from retrieved evidence."
        ),
    )
    out = await validate_citations_node(state)
    report = out["final_report"]
    # Bold unbracketed **SRC-004** resolved to clickable Markdown link
    assert "[SRC-004](https://indiankanoon.org/doc/182505906/)" in report
    assert "**SRC-004**" not in report
    assert out["citation_validation"]["links_resolved"] == 1
    # Section 2 (30) matched cleanly; only Section 99 flagged once without duplicate Citation Audit box
    assert "Section 2(30)" not in " | ".join(out["citation_validation"]["unverified_claims"])
    assert "Citation Audit:" not in report
    assert report.count("Verification Audit Alert") == 1


@pytest.mark.asyncio
async def test_verify_answer_deterministic_mode_skips_llm_audit(monkeypatch):
    from backend.app.agents.nodes.verify_answer import verify_answer_node
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ENABLE_ANSWER_VERIFICATION", "deterministic")
    monkeypatch.setattr(settings, "VERIFY_TARGETED_RESCUE", False)
    monkeypatch.setattr(
        research_llm_factory,
        "get_chat_model",
        lambda **kw: (_ for _ in ()).throw(AssertionError("Call #3 LLM must not run in deterministic mode")),
    )

    records = [
        {
            "source_id": "SRC-004",
            "title": "Section 2 (30) in CGST Act",
            "url": "https://indiankanoon.org/doc/182505906/",
            "source_tier": "verified_secondary",
            "fetch_status": "fetched",
            "excerpt": "Section 2 (30) composite supply definition.",
        }
    ]
    ok_out = await verify_answer_node(
        ResearchState(query="Composite supply?", evidence_records=records, final_report="- See Section 2(30).")
    )
    assert ok_out["verification_result"]["status"] == "PASS"
