from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from backend.app.agents.prompts import GST_RESEARCHER_SYSTEM_PROMPT, VERIFY_ANSWER_PROMPT
from backend.app.agents.state import ResearchState
from backend.app.core.config import settings
from backend.app.core.logging_utils import (
    make_node_error,
    make_trace_entry,
    reset_log_context,
    set_log_context,
    strip_thinking_tags,
)
from backend.app.knowledge.store import get_knowledge_store
from backend.app.llm.factory import (
    apply_qwen3_no_think_prefix,
    invoke_llm_with_streaming,
    llm_factory,
    research_llm_factory,
)

logger = logging.getLogger(__name__)

_MAX_VERIFY_EXCERPT_CHARS = 1100
_MAX_VERIFY_EVIDENCE_TOTAL_CHARS = 5000

_FOOTNOTE_EVIDENCE_RE = re.compile(
    r"\b(?:substituted|omitted|for\s+the\s+words|for\s+['\"]{1,2}due\s+date)\b",
    re.IGNORECASE,
)
_NUMERIC_OR_DATE_CLAIM_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?\s*(?:crore|lakh|%|percent|days|months|years)|"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"notification\s+no\.?\s*\d+/\d{4}|circular\s+no\.?\s*\d+/\d+/\d{4})\b",
    re.IGNORECASE,
)
_VERDICT_LINE_RE = re.compile(
    r"^\*\*(Yes|No|Conditional[^*]*|Further Verification Required)\*\*\s*\[([^\]]+)\]",
    re.MULTILINE,
)
_TRAP_CITE_SCAN_RE = re.compile(
    r"\b(?:Section\s+(?:2\(77\)|2\(5\)|8\(1\)\([ab]\)|9\(5\)|12\(4\)\(a\)|13\(8\)\(b\))|Rule\s+(?:46A|62)|GSTR-6)(?!\w)",
    re.IGNORECASE,
)


class _VerifyIssue(BaseModel):
    claim: str = ""
    state: str = ""  # CONTRADICTED | MISSING_EVIDENCE | UNRESOLVED
    severity: str = "MINOR"
    source_id: str = ""
    correction: str = ""
    suggested_query: str = ""


class _VerifySchema(BaseModel):
    status: str = "PASS"
    issues: list[_VerifyIssue] = Field(default_factory=list)


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned, _ = strip_thinking_tags(text)
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    raise ValueError("No JSON object found in verification response")


def detect_verification_triggers(draft: str, evidence_records: list[dict[str, Any]]) -> list[str]:
    """Deterministic risk-gate deciding whether Call #3 micro-audit is needed."""
    triggers: list[str] = []
    evidence_text = " ".join((e.get("excerpt") or "") for e in evidence_records)

    if _FOOTNOTE_EVIDENCE_RE.search(evidence_text):
        triggers.append("amendment_footnote_cues")
    if _NUMERIC_OR_DATE_CLAIM_RE.search(draft):
        triggers.append("numeric_or_date_claims")
    if not any(e.get("source_tier") == "official" for e in evidence_records):
        triggers.append("no_official_source")
    if "not found in the retrieved sources" in draft.lower():
        triggers.append("missing_provision_disclaimer")
    if _TRAP_CITE_SCAN_RE.search(draft or ""):
        triggers.append("statutory_confusion_cue")

    verdict_match = _VERDICT_LINE_RE.search(draft)
    if verdict_match:
        tag = verdict_match.group(2).strip().upper()
        has_why_yes = bool(re.search(r"\*\*Why Yes\*\*", draft))
        has_why_no = bool(re.search(r"\*\*Why No\b", draft))
        if tag in ("NOT PERMITTED", "NOT APPLICABLE") and has_why_yes and not has_why_no:
            triggers.append("verdict_branch_mismatch")
        elif tag in ("PERMITTED", "APPLICABLE") and has_why_no and not has_why_yes:
            triggers.append("verdict_branch_mismatch")

    return triggers


def _build_compressed_evidence(evidence_records: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    used = 0
    seen_keys: set[str] = set()
    for e in evidence_records:
        ckey = e.get("canonical_key") or e.get("sha256_hash") or ""
        if ckey and not str(ckey).startswith("snippet-"):
            if ckey in seen_keys:
                continue
            seen_keys.add(ckey)
        excerpt = (e.get("excerpt") or "").strip()[:_MAX_VERIFY_EXCERPT_CHARS]
        block = f"[{e.get('source_id')}] ({e.get('source_tier')}) {e.get('title')}: {excerpt}"
        if blocks and used + len(block) > _MAX_VERIFY_EVIDENCE_TOTAL_CHARS:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


def _format_audit_banner(status: str, issues: list[_VerifyIssue]) -> str:
    relevant = [
        i for i in issues if (i.severity or "").upper() == "CRITICAL" or status == "FAIL"
    ] or issues[:2]
    lines = ["**Verification Audit Alert**: Cross-check flagged potential discrepancy against retrieved sources:"]
    for issue in relevant[:3]:
        src = f" ({issue.source_id})" if issue.source_id else ""
        lines.append(f"- **Claim**: {issue.claim.strip()} → **Correction{src}**: {issue.correction.strip()}")
    return "\n\n---\n> " + "\n> ".join(lines)


async def verify_answer_node(state: ResearchState) -> dict[str, Any]:
    """Node 3b: Risk-gated lightweight LLM Call #3 verifying draft claims against retrieved evidence."""
    t0 = time.perf_counter()
    tokens = set_log_context(
        conversation_id=state.conversation_id,
        research_id=state.research_id,
        node="verify_answer",
        tier=state.search_tier,
    )
    errors = list(state.node_errors)
    trace = list(state.execution_trace)

    try:
        mode = (settings.ENABLE_ANSWER_VERIFICATION or "risk_only").strip().lower()
        if (
            mode == "off"
            or state.llm_unconfigured_guidance
            or state.needs_clarification
            or state.error_message
            or not state.evidence_records
            or not (state.final_report or "").strip()
        ):
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("verify_answer", state.search_tier, "skipped", dur, {"mode": mode}))
            return {
                "current_step": "verify_answer",
                "verification_result": {"status": "SKIPPED", "mode": mode, "triggers": [], "issues": []},
                "execution_trace": trace,
            }

        draft = state.final_report
        triggers = detect_verification_triggers(draft, state.evidence_records)
        if mode == "risk_only" and not triggers:
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(
                make_trace_entry("verify_answer", state.search_tier, "skipped_low_risk", dur, {"mode": mode})
            )
            return {
                "current_step": "verify_answer",
                "verification_result": {"status": "SKIPPED_LOW_RISK", "mode": mode, "triggers": [], "issues": []},
                "execution_trace": trace,
            }

        factory = research_llm_factory if research_llm_factory.is_configured() else llm_factory
        if not factory.is_configured():
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("verify_answer", state.search_tier, "skipped", dur, {"reason": "unconfigured"}))
            return {
                "current_step": "verify_answer",
                "verification_result": {"status": "SKIPPED", "mode": mode, "triggers": triggers, "issues": []},
                "execution_trace": trace,
            }

        evidence_text = _build_compressed_evidence(state.evidence_records)
        effective_query = (state.extracted_facts or {}).get("effective_query") or state.query
        prompt = VERIFY_ANSWER_PROMPT.format(
            query=effective_query,
            advisory=draft[:3500],
            evidence=evidence_text,
        )
        prompt = apply_qwen3_no_think_prefix(prompt, factory.model_name)

        try:
            try:
                verify_llm = factory.get_chat_model(
                    max_tokens=settings.VERIFY_LLM_MAX_TOKENS,
                    reasoning_effort="none",
                )
            except TypeError:
                verify_llm = factory.get_chat_model(max_tokens=settings.VERIFY_LLM_MAX_TOKENS)

            raw_text = await invoke_llm_with_streaming(
                verify_llm,
                [
                    SystemMessage(content="Return valid JSON only. No commentary outside JSON."),
                    HumanMessage(content=prompt),
                ],
            )
            parsed = _VerifySchema.model_validate(_extract_json_object(raw_text))
        except Exception as audit_err:
            logger.warning(f"Verification Call #3 failed non-fatally: {audit_err}")
            errors.append(make_node_error("verify_answer", "llm_audit", audit_err))
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("verify_answer", state.search_tier, "error", dur, error=str(audit_err)))
            return {
                "current_step": "verify_answer",
                "verification_result": {
                    "status": "ERROR",
                    "mode": mode,
                    "triggers": triggers,
                    "issues": [],
                    "error": str(audit_err),
                },
                "execution_trace": trace,
                "node_errors": errors,
            }

        status_upper = (parsed.status or "PASS").strip().upper()
        if status_upper not in ("PASS", "WARN", "FAIL"):
            status_upper = "WARN" if parsed.issues else "PASS"

        updated_report = draft
        repaired = False
        followup_queries: list[str] = []

        # Deterministic statutory trap check (catches Section 2(77), Rule 46A, Section 8(1)(a)/(b) regardless of LLM audit)
        store = get_knowledge_store(settings.KNOWLEDGE_DB_PATH)
        for cited_hit in dict.fromkeys(_TRAP_CITE_SCAN_RE.findall(draft or "")):
            check = store.check_citation_existence(cited_hit)
            if check.get("status") == "trap_misattribution" and check.get("misuse_note"):
                parsed.issues.append(
                    _VerifyIssue(
                        claim=f"Cited '{cited_hit}'",
                        state="CONTRADICTED",
                        severity="CRITICAL",
                        source_id="",
                        correction=check["misuse_note"],
                    )
                )
                status_upper = "FAIL"

        # Normalize 4-state issue tags and separate MISSING_EVIDENCE from CONTRADICTED
        resolved_issues: list[_VerifyIssue] = []
        for iss in parsed.issues:
            iss_state = (iss.state or "").strip().upper()
            if iss_state == "MISSING_EVIDENCE":
                check = store.check_citation_existence(iss.claim)
                if check.get("exists") and state.verification_retrieval_attempts < 1:
                    q_hint = (iss.suggested_query or check.get("citation_display") or iss.claim).strip()
                    if q_hint and q_hint not in followup_queries:
                        followup_queries.append(q_hint[:100])
            resolved_issues.append(iss)
        parsed.issues = resolved_issues

        has_contradiction = any(
            (i.state or "").upper() == "CONTRADICTED" or (not i.state and (i.severity or "").upper() == "CRITICAL")
            for i in parsed.issues
        )
        if followup_queries and state.verification_retrieval_attempts < 1:
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(
                make_trace_entry(
                    "verify_answer",
                    state.search_tier,
                    "re_retrieve",
                    dur,
                    {"followup_queries": followup_queries},
                )
            )
            return {
                "current_step": "verify_answer",
                "final_report": draft,
                "verification_followup_queries": followup_queries[:3],
                "verification_retrieval_attempts": state.verification_retrieval_attempts + 1,
                "verification_result": {
                    "status": "WARN",
                    "mode": mode,
                    "repaired": False,
                    "triggers": triggers,
                    "followup_queries": followup_queries[:3],
                    "issues": [i.model_dump() for i in parsed.issues],
                },
                "execution_trace": trace,
                "node_errors": errors,
            }

        if (status_upper == "FAIL" or has_contradiction) and parsed.issues:
            if settings.VERIFY_AUTO_REPAIR and llm_factory.is_configured():
                try:
                    repair_notes = "\n".join(
                        f"- {i.claim} -> {i.correction} ({i.source_id})"
                        for i in parsed.issues
                    )
                    repair_prompt = (
                        "Revise ONLY the flagged errors in the GST advisory below using the corrections "
                        "and Retrieved Evidence. Keep the exact bullet format and SRC-XXX links.\n\n"
                        f"Corrections required:\n{repair_notes}\n\n"
                        f"Original Advisory:\n{draft}\n\n"
                        f"Evidence:\n{evidence_text}"
                    )
                    try:
                        repair_llm = llm_factory.get_chat_model(reasoning_effort="none")
                    except TypeError:
                        repair_llm = llm_factory.get_chat_model()
                    repaired_raw = await invoke_llm_with_streaming(
                        repair_llm,
                        [
                            SystemMessage(content=GST_RESEARCHER_SYSTEM_PROMPT),
                            HumanMessage(content=repair_prompt),
                        ],
                    )
                    repaired_clean, _ = strip_thinking_tags(repaired_raw)
                    if repaired_clean.strip():
                        updated_report = repaired_clean.strip()
                        repaired = True
                except Exception as repair_err:
                    logger.warning(f"Verification auto-repair failed; appending audit banner instead: {repair_err}")
                    updated_report = draft.rstrip() + _format_audit_banner(status_upper, parsed.issues)
            else:
                updated_report = draft.rstrip() + _format_audit_banner(status_upper, parsed.issues)

        result_payload = {
            "status": status_upper,
            "mode": mode,
            "repaired": repaired,
            "triggers": triggers,
            "issues": [i.model_dump() for i in parsed.issues],
        }
        dur = int((time.perf_counter() - t0) * 1000)
        trace.append(
            make_trace_entry(
                "verify_answer",
                state.search_tier,
                "ok",
                dur,
                {"status": status_upper, "triggers": len(triggers), "issues": len(parsed.issues)},
            )
        )
        logger.info(f"Completed verify_answer in {dur}ms: status={status_upper} issues={len(parsed.issues)}")

        return {
            "current_step": "verify_answer",
            "final_report": updated_report,
            "verification_followup_queries": [],
            "verification_result": result_payload,
            "execution_trace": trace,
            "node_errors": errors,
        }
    finally:
        reset_log_context(tokens)
