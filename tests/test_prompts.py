from __future__ import annotations

from pathlib import Path

from backend.app.agents.prompts import (
    FINAL_ANSWER_MEMORANDUM_PROMPT,
    QUERY_UNDERSTANDING_PROMPT,
    UNIFIED_GST_LEGAL_REASONING_PROMPT,
    VERIFY_ANSWER_PROMPT,
)


def test_query_understanding_prompt_for_small_models():
    assert "{current_date}" in QUERY_UNDERSTANDING_PROMPT
    assert "{current_fy}" in QUERY_UNDERSTANDING_PROMPT
    assert "{context}" in QUERY_UNDERSTANDING_PROMPT
    assert "{query}" in QUERY_UNDERSTANDING_PROMPT
    assert "needs_clarification" not in QUERY_UNDERSTANDING_PROMPT
    assert "clarification_question" not in QUERY_UNDERSTANDING_PROMPT
    assert '"missing_facts"' in QUERY_UNDERSTANDING_PROMPT
    assert '"assumptions"' in QUERY_UNDERSTANDING_PROMPT
    assert "stated_facts" in QUERY_UNDERSTANDING_PROMPT
    assert "Short / underspecified query" in QUERY_UNDERSTANDING_PROMPT
    assert "Example F:" in QUERY_UNDERSTANDING_PROMPT
    assert "Example H:" in QUERY_UNDERSTANDING_PROMPT
    assert "negative facts" in QUERY_UNDERSTANDING_PROMPT
    assert "search_queries" in QUERY_UNDERSTANDING_PROMPT
    assert "time_range" in QUERY_UNDERSTANDING_PROMPT


def test_unified_gst_legal_reasoning_prompt_structure():
    """Verify concise direct conclusion, evidence-only allowlist, abstention, and missing-facts scoping."""
    assert "Direct Opening" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "Logical Reasoning Bullets" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "Missing Inputs, Assumptions & Statutory Thresholds" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "STRICT EVIDENCE-ONLY PROVISION ALLOWLIST" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "MANDATORY ABSTENTION ON GAPS" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "{allowed_provisions}" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "**Yes**" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "**No**" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "Never open with vague hedging" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "never respond to analytical/brainstorm prompts" in UNIFIED_GST_LEGAL_REASONING_PROMPT.lower()
    assert "STATUTORY DIRECTION & THRESHOLD FIDELITY" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "{user_role}" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "1. **Direct Verdict**:" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "include ONLY `**Why Yes**`" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "include ONLY `**Why No**`" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "NEVER output bracketed status tags" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "NEVER force `**Conditional" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert 'Use `[PERMITTED]`' not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert 'Use `[APPLICABLE]`' not in UNIFIED_GST_LEGAL_REASONING_PROMPT

    assert "{current_date}" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "{current_fy}" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "{preceding_fy}" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "TEMPORAL REFERENCE BASELINE" in UNIFIED_GST_LEGAL_REASONING_PROMPT

    assert "STATUTORY SUBJECT ALIGNMENT" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "Article 279A" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "ERP VS PORTAL JURISDICTION" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "STRICT GST / INDIRECT TAX SCOPE" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "Income Tax / Direct Tax" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "SRC-001" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "unverified_fallback" in UNIFIED_GST_LEGAL_REASONING_PROMPT

    assert "Section 9(1) vs 15(5)" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "183/15/2022" not in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "OPERATIVE TEXT VS AMENDMENT FOOTNOTES" in UNIFIED_GST_LEGAL_REASONING_PROMPT
    assert "{advisory}" in VERIFY_ANSWER_PROMPT
    assert "internal self-contradiction" in VERIFY_ANSWER_PROMPT
    assert FINAL_ANSWER_MEMORANDUM_PROMPT == UNIFIED_GST_LEGAL_REASONING_PROMPT


def test_workspace_rules_updated():
    format_rule = Path(__file__).resolve().parent.parent / ".agents" / "rules" / "gst-advisory-format.md"
    assert format_rule.exists()
    format_content = format_rule.read_text(encoding="utf-8")
    assert "Flexible Structure" in format_content
    assert "Plain-English Bulleted Clarity" in format_content

    search_rule = Path(__file__).resolve().parent.parent / ".agents" / "rules" / "search-provider-policy.md"
    assert search_rule.exists()
    search_content = search_rule.read_text(encoding="utf-8")
    assert "3-Tier Official-First Search & Fallback Policy" in search_content
    assert "ALLOW_UNVERIFIED_FALLBACK" in search_content
