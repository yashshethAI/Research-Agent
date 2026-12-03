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
    assert route_after_understanding(state1) == "clarify_or_unconfigured"

    state2 = ResearchState(llm_unconfigured_guidance="Setup required")
    assert route_after_understanding(state2) == "clarify_or_unconfigured"

    state3 = ResearchState(needs_clarification=False, llm_unconfigured_guidance=None)
    assert route_after_understanding(state3) == "retrieve"


def test_routing_after_retrieval():
    state1 = ResearchState(should_refine_search=True)
    assert route_after_retrieval(state1) == "escalate_tier"

    state2 = ResearchState(should_refine_search=False)
    assert route_after_retrieval(state2) == "synthesize"


@pytest.mark.asyncio
async def test_understand_query_strips_think_tags_and_triggers_clarification(monkeypatch):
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
    assert out["needs_clarification"] is True
    assert "30 Nov 2021" in (out["clarification_prompt"] or "")
    # site: token stripped deterministically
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
        final_report="**No** ([NOT PERMITTED])\n- Timeline applies (SRC-002).\n- Reply via DRC-01A [SRC-004], [SRC-002, SRC-004], or [Section 143](SRC-002, SRC-004).",
    )

    out = await validate_citations_node(state)
    report = out["final_report"]
    assert "**No** [NOT PERMITTED]" in report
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
async def test_understand_query_enforces_one_shot_clarification_and_isolates_history(monkeypatch):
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
        {"role": "assistant", "content": "What type of vehicle is it?", "metadata": {"needs_clarification": True}},
    ]
    state = ResearchState(
        conversation_id="conv-one-shot",
        research_id="res-one-shot",
        query="It is a goods transport truck for business deliveries",
        messages=history,
    )
    out = await understand_query_node(state)
    # One-shot clarification prevents looping again
    assert out["needs_clarification"] is False
    # Old unrelated FY 2017-18 textile question must not leak into active context
    assert "textile refund" not in captured_prompts[0]
    # Root vehicle question + follow-up preserved together
    assert "motor vehicle repair and insurance" in out["extracted_facts"]["effective_query"]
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
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "MAX_EVIDENCE_SOURCES_FOR_LLM", 6)
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    captured_prompts: list[str] = []

    class _StreamingAnswerLLM:
        async def astream(self, messages):
            captured_prompts.append(messages[1].content)
            yield SimpleNamespace(
                content=(
                    '{"verdict": "PERMITTED", "verdict_family": "action", '
                    '"why_yes": [{"text": "Exempt under Section 22.", "src": ["SRC-001"]}], '
                    '"why_no": [], "compliance": []}'
                )
            )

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
        for i in range(1, 9)
    ]
    state = ResearchState(
        query="Is GST registration mandatory for Rs 18 lakh turnover in Gujarat?",
        evidence_records=oversized_records,
    )
    out = await synthesize_answer_node(state)
    assert "[PERMITTED]" in out["final_report"]
    assert len(captured_prompts) == 1
    # 6 sources (MAX_EVIDENCE_SOURCES_FOR_LLM=6) * 1000-char excerpt cap = 6000 X's (plus prompt template X chars)
    assert captured_prompts[0].count("X" * 1000) == 6
    evidence_section = captured_prompts[0].split("Retrieved Evidence:")[1].split("Facts & Assumptions:")[0]
    assert len(evidence_section.strip()) <= 9000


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
async def test_validate_citations_flags_verdict_reasoning_mismatch():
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
            "**No** ([NOT PERMITTED])\n\n"
            "**Why Yes**\n- Compulsory under [Section 24](SRC-001)."
        ),
    )
    out = await validate_citations_node(state)
    assert "**No** [NOT PERMITTED]" in out["final_report"]
    assert any("Verdict-Reasoning Mismatch" in c for c in out["citation_validation"]["unverified_claims"])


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
async def test_understand_query_resets_clarification_on_unrelated_new_question(monkeypatch):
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
                    '"target_sections": ["Section 50", "Section 74"], "needs_clarification": false, '
                    '"clarification_question": "", "missing_facts": [], '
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
    # Must NOT merge unrelated machinery query even though both mention 'lakh'
    assert "machinery" not in out["extracted_facts"]["effective_query"].lower()
    active_ctx_section = captured_prompts[0].split("Active Conversation Context:")[1]
    assert "machinery" not in active_ctx_section.lower()
    assert "new independent gst topic" in active_ctx_section.lower()
    assert "collects ₹1 lakh GST" in out["extracted_facts"]["effective_query"]


@pytest.mark.asyncio
async def test_understand_query_handles_empty_clarification_question_and_skips_queries(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    # Case 1: needs_clarification=true with empty question but missing_facts -> synthesizes prompt & skips search queries
    class _MissingFactsOnlyLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Input Tax Credit"], "financial_year": "FY 2019-20", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 16(4)"], "needs_clarification": true, '
                    '"clarification_question": "", "missing_facts": ["GSTR-3B filing date"], '
                    '"search_queries": ["unused query"], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _MissingFactsOnlyLLM())
    out1 = await understand_query_node(ResearchState(query="Is FY 2019-20 ITC valid?"))
    assert out1["needs_clarification"] is True
    assert "GSTR-3B filing date" in (out1["clarification_prompt"] or "")
    assert out1["search_queries"] == []

    # Case 2: needs_clarification=true with empty question AND empty missing_facts -> falls back to retrieval
    class _EmptyClarifyLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Input Tax Credit"], "financial_year": "FY 2019-20", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 16(4)"], "needs_clarification": true, '
                    '"clarification_question": "", "missing_facts": [], '
                    '"search_queries": ["Section 16(4) ITC time limit"], "time_range": null}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _EmptyClarifyLLM())
    out2 = await understand_query_node(ResearchState(query="What is Section 16(4) time limit?"))
    assert out2["needs_clarification"] is False
    assert out2["clarification_prompt"] is None
    assert len(out2["search_queries"]) >= 1


@pytest.mark.asyncio
async def test_validate_citations_normalizes_taxability_tag_and_adds_snippet_notice():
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
        final_report="**No** [NOT PERMITTED]\n\n**Why No**\n- Excluded under Schedule III [SRC-001].",
    )
    out = await validate_citations_node(state)
    assert "**No** [NOT APPLICABLE]" in out["final_report"]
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
async def test_advisory_renderer_verdicts_and_validate_citations_resolution():
    from backend.app.agents.advisory_renderer import render_advisory

    # Action family: PERMITTED, NOT_PERMITTED, CONDITIONAL
    md_perm = render_advisory({
        "verdict": "PERMITTED",
        "verdict_family": "action",
        "why_yes": [{"text": "ITC is allowed under Section 16(5).", "src": ["SRC-001"]}],
        "why_no": [{"text": "Should not appear for PERMITTED.", "src": ["SRC-001"]}],
        "compliance": [{"text": "Claim in GSTR-3B.", "src": ["SRC-001"]}],
    })
    assert md_perm.startswith("**Yes** [PERMITTED]")
    assert "**Why Yes**" in md_perm
    assert "**Why No" not in md_perm
    assert "**Compliance & Procedural Notes**" in md_perm

    md_not_perm = render_advisory({
        "verdict": "NOT_PERMITTED",
        "verdict_family": "action",
        "why_yes": [{"text": "Should not appear.", "src": ["SRC-001"]}],
        "why_no": [{"text": "Blocked under Section 17(5)(a).", "src": ["SRC-001"]}],
        "compliance": [],
    })
    assert md_not_perm.startswith("**No** [NOT PERMITTED]")
    assert "**Why No**" in md_not_perm
    assert "**Why Yes**" not in md_not_perm

    md_cond_levy = render_advisory({
        "verdict": "CONDITIONAL",
        "verdict_family": "levy",
        "why_yes": [{"text": "RCM applies on sitting fees.", "src": ["SRC-001"]}],
        "why_no": [{"text": "Salary with Section 192 TDS is excluded.", "src": ["SRC-001"]}],
        "compliance": [],
    })
    assert md_cond_levy.startswith("**Conditional (Yes, subject to conditions)** [APPLICABLE SUBJECT TO CONDITIONS]")
    assert "**Why Yes**" in md_cond_levy
    assert "**Why No (Exceptions / When Not Applicable)**" in md_cond_levy

    md_verif = render_advisory({
        "verdict": "FURTHER_VERIFICATION",
        "verdict_family": "levy",
        "why_yes": [],
        "why_no": [{"text": "Official notification text missing.", "src": ["SRC-001"]}],
        "compliance": [],
    })
    assert md_verif.startswith("**Further Verification Required** [FURTHER VERIFICATION REQUIRED]")

    # Verify validate_citations resolves [SRC-001] links produced by render_advisory
    state = ResearchState(
        query="Is ITC permitted under Section 16(5)?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "CGST Section 16",
                "url": "https://taxinformation.cbic.gov.in/sec16.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "section_or_rule": "Section 16(5)",
                "excerpt": "Section 16(5) allows retrospective ITC.",
                "verified": True,
            }
        ],
        structured_advisory={
            "verdict": "PERMITTED",
            "verdict_family": "action",
            "why_yes": [{"text": "ITC is allowed under Section 16(5).", "src": ["SRC-001"]}],
            "why_no": [],
            "compliance": [],
        },
        final_report=md_perm,
    )
    out = await validate_citations_node(state)
    assert "https://taxinformation.cbic.gov.in/sec16.html" in out["final_report"]
    assert out["citation_validation"]["links_resolved"] == 1
    assert out["citation_validation"]["unverified_claims"] == []


@pytest.mark.asyncio
async def test_synthesize_answer_invalid_json_retries_and_falls_back_to_freetext(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    calls: list[str | None] = []

    class _InvalidJsonLLM:
        async def astream(self, messages):
            yield SimpleNamespace(content="**Yes** [PERMITTED]\n\n**Why Yes**\n- Allowed under [SRC-001].")

    def fake_get_chat_model(max_tokens=None, reasoning_effort=None):
        calls.append(reasoning_effort)
        return _InvalidJsonLLM()

    monkeypatch.setattr(llm_factory, "get_chat_model", fake_get_chat_model)
    state = ResearchState(
        query="Is ITC allowed?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "CBIC Section 16",
                "url": "https://taxinformation.cbic.gov.in/sec16.html",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "excerpt": "ITC is allowed.",
            }
        ],
    )
    out = await synthesize_answer_node(state)
    assert calls == [None, "none"]
    assert out["structured_advisory"] is None
    assert "**Yes** [PERMITTED]" in out["final_report"]
    assert any(err["substep"] == "json_parse" for err in out["node_errors"])


def test_grounding_ungrounded_tokens_positive_and_negative():
    from backend.app.tools.grounding import ungrounded_tokens

    excerpts = [
        "Vide Notification dated 30 November 2021, turnover threshold is Rs. 5 crore and tax rate is 18 per cent under Section 16(4) and Rule 48(4). Limit Rs. 1,80,000."
    ]
    # Positive grounding: normalized currency, commas, 'per cent' -> '%', ordinal day, Section/Rule
    good_bullet = "Under Section 16(4) and Rule 48(4), turnover above ₹5 crore up to 30th November, 2021 attracts 18% on ₹180000."
    assert ungrounded_tokens(good_bullet, excerpts) == []

    # Negative grounding: fabricated amount, percentage, date, and section
    bad_bullet = "Under Section 99(1), turnover above ₹20 crore by 15 August 2025 attracts 28%."
    missing = ungrounded_tokens(bad_bullet, excerpts)
    assert any("20 crore" in m for m in missing)
    assert any("28%" in m for m in missing)
    assert any("15 August 2025" in m for m in missing)
    assert any("Section 99(1)" in m for m in missing)


@pytest.mark.asyncio
async def test_validate_citations_removes_ungrounded_bullet_in_json_path():
    from backend.app.agents.advisory_renderer import render_advisory

    advisory = {
        "verdict": "CONDITIONAL",
        "verdict_family": "action",
        "why_yes": [
            {"text": "Allowed under Section 16(5) up to 30 November 2021.", "src": ["SRC-001"]},
            {"text": "Hallucinated 25 crore threshold under Section 99(9).", "src": ["SRC-001"]},
        ],
        "why_no": [],
        "compliance": [],
    }
    state = ResearchState(
        query="Is ITC allowed under Section 16(5)?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Circular 211/5/2024",
                "url": "https://www.cbic.gov.in/cir211.pdf",
                "authority": "CBIC",
                "source_tier": "official",
                "fetch_status": "fetched",
                "excerpt": "Section 16(5) allows ITC up to 30th November 2021.",
                "verified": True,
            }
        ],
        structured_advisory=advisory,
        final_report=render_advisory(advisory),
    )
    out = await validate_citations_node(state)
    assert "Allowed under Section 16(5)" in out["final_report"]
    assert "Hallucinated 25 crore" not in out["final_report"]
    assert "Citation Audit:" in out["final_report"]
    assert len(out["citation_validation"]["unverified_claims"]) == 1
    # Score: 1 official (30) + 1 fetched (8) - 1 unverified claim (10) = 28
    assert out["citation_validation"]["confidence_score"] == 28


@pytest.mark.asyncio
async def test_verify_answer_deterministic_mode_skips_llm_and_narrows_numeric_trigger(monkeypatch):
    from backend.app.agents.nodes.verify_answer import (
        detect_verification_triggers,
        verify_answer_node,
    )
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ENABLE_ANSWER_VERIFICATION", "deterministic")
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    def _no_llm(*args, **kwargs):
        raise AssertionError("LLM must never be called in deterministic mode")

    monkeypatch.setattr(llm_factory, "get_chat_model", _no_llm)
    monkeypatch.setattr(research_llm_factory, "get_chat_model", _no_llm)

    evidence = [
        {
            "source_id": "SRC-001",
            "title": "Rule 48(4)",
            "url": "https://taxinformation.cbic.gov.in/rule48.html",
            "source_tier": "official",
            "fetch_status": "fetched",
            "excerpt": "E-invoicing applies where aggregate turnover exceeds ₹5 crore.",
        }
    ]

    # Grounded figure must NOT fire numeric_or_date_claims trigger
    grounded_draft = "**Yes** [APPLICABLE]\n\n**Why Yes**\n- Applies above Rs. 5 crore [SRC-001]."
    assert "numeric_or_date_claims" not in detect_verification_triggers(grounded_draft, evidence)

    out_pass = await verify_answer_node(
        ResearchState(query="E-invoice?", evidence_records=evidence, final_report=grounded_draft)
    )
    assert out_pass["verification_result"]["status"] == "PASS"
    assert out_pass["verification_result"]["mode"] == "deterministic"

    # Ungrounded figure MUST fire numeric_or_date_claims trigger and return WARN in deterministic mode
    ungrounded_draft = "**Yes** [APPLICABLE]\n\n**Why Yes**\n- Applies above ₹50 crore [SRC-001]."
    assert "numeric_or_date_claims" in detect_verification_triggers(ungrounded_draft, evidence)

    out_warn = await verify_answer_node(
        ResearchState(query="E-invoice?", evidence_records=evidence, final_report=ungrounded_draft)
    )
    assert out_warn["verification_result"]["status"] == "WARN"
    assert len(out_warn["verification_result"]["issues"]) == 1


@pytest.mark.asyncio
async def test_verify_answer_auto_repair_rechecks_grounding(monkeypatch):
    from backend.app.agents.nodes.verify_answer import verify_answer_node
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ENABLE_ANSWER_VERIFICATION", "always")
    monkeypatch.setattr(settings, "VERIFY_AUTO_REPAIR", True)
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    class _AuditFailLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"status": "FAIL", "issues": [{"claim": "10 crore", '
                    '"severity": "CRITICAL", "source_id": "SRC-001", '
                    '"correction": "Threshold is 5 crore."}]}'
                )
            )

    class _RepairWithNewBadTokenLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content="**Yes** [APPLICABLE]\n\n**Why Yes**\n- Applies above ₹5 crore and under Section 99(9) [SRC-001]."
            )

    monkeypatch.setattr(
        research_llm_factory,
        "get_chat_model",
        lambda max_tokens=None, reasoning_effort=None: _AuditFailLLM(),
    )
    monkeypatch.setattr(
        llm_factory,
        "get_chat_model",
        lambda max_tokens=None, reasoning_effort=None: _RepairWithNewBadTokenLLM(),
    )

    state = ResearchState(
        query="Is e-invoicing applicable?",
        evidence_records=[
            {
                "source_id": "SRC-001",
                "title": "Rule 48(4)",
                "url": "https://taxinformation.cbic.gov.in/rule48.html",
                "source_tier": "official",
                "fetch_status": "fetched",
                "excerpt": "E-invoicing applies where aggregate turnover exceeds ₹5 crore.",
            }
        ],
        structured_advisory={"verdict": "PERMITTED", "verdict_family": "levy", "why_yes": [], "why_no": [], "compliance": []},
        final_report="**Yes** [APPLICABLE]\n\n**Why Yes**\n- Applies above ₹10 crore [SRC-001].",
    )
    out = await verify_answer_node(state)
    assert out["verification_result"]["repaired"] is True
    assert out["structured_advisory"] is None
    assert len(out["verification_result"]["post_repair_ungrounded"]) == 1
    assert "Section 99(9)" in out["verification_result"]["post_repair_ungrounded"][0]["ungrounded"]


@pytest.mark.asyncio
async def test_understand_query_runs_heuristics_when_llm_succeeds(monkeypatch):
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)
    monkeypatch.setattr(research_llm_factory, "is_configured", lambda: True)

    class _PlannerLLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(
                content=(
                    '{"gst_topics": ["Input Tax Credit"], '
                    '"financial_year": "FY 2099-00", '
                    '"taxpayer_type": "Regular Registered Taxable Person", '
                    '"target_sections": ["Section 16(4)", "Section 16(5)"], '
                    '"needs_clarification": false, '
                    '"clarification_question": "", '
                    '"missing_facts": [], '
                    '"search_queries": ["Section 16(4) FY 2019-20 ITC"], '
                    '"time_range": "year"}'
                )
            )

    monkeypatch.setattr(research_llm_factory, "get_chat_model", lambda max_tokens=None: _PlannerLLM())

    state = ResearchState(query="What is the Section 16(4) ITC position for FY 2019-20?")
    out = await understand_query_node(state)

    # FY and time_range come deterministically from _heuristic_fallback
    assert out["extracted_facts"]["financial_year"] == "FY 2019-20"
    assert out["search_time_range"] is None
    # Section 16(4) from heuristic (no duplicate), Section 16(5) added by LLM because absent from query
    assert out["research_plan"]["target_sections"] == ["Section 16(4)", "Section 16(5)"]
