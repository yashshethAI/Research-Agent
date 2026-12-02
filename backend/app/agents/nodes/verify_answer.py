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
from backend.app.core.fiscal import get_indian_fiscal_calendar
from backend.app.core.logging_utils import (
    make_node_error,
    make_trace_entry,
    reset_log_context,
    set_log_context,
    strip_thinking_tags,
)
from backend.app.llm.factory import invoke_llm_with_streaming, llm_factory, research_llm_factory

logger = logging.getLogger(__name__)

_MAX_VERIFY_EXCERPT_CHARS = 1100
_MAX_VERIFY_EVIDENCE_TOTAL_CHARS = 5000
_MAX_VERIFY_CLAIM_MAP_CHARS = 2400

_FOOTNOTE_EVIDENCE_RE = re.compile(
    r"\b(?:substituted|omitted|for\s+the\s+words|for\s+['\"]{1,2}due\s+date)\b",
    re.IGNORECASE,
)
_NUMERIC_OR_DATE_CLAIM_RE = re.compile(
    r"(?:(?:₹|rs\.?)\s*\d[\d,]*(?:\.\d+)?)|"
    r"\b(?:\d+(?:\.\d+)?\s*(?:crore|lakh|%|percent|days|months|years)|"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"threshold|limit|cap|irrespective|mandatory|preceding\s+financial\s+year|turnover|"
    r"job\s*work|inter-?state|e-?way|self-?invoice|e-?invoic|194q|393|income-?tax\s+act|"
    r"credit\s+note|cancellation|demo\s+vehicle|cash\s+ledger|inverted\s+duty|"
    r"notification\s+no\.?\s*\d+/\d{4}|circular\s+no\.?\s*\d+/\d+/\d{4})\b",
    re.IGNORECASE,
)
_VERDICT_LINE_RE = re.compile(
    r"^\*\*(Yes|No|Conditional[^*]*|Further Verification Required)\*\*(?:\s*(?:\(\s*)?\[([^\]]+)\](?:\s*\))?)?",
    re.MULTILINE,
)
_SRC_REF_INLINE_RE = re.compile(r"\b(SRC-\d{3})\b", re.IGNORECASE)
_MD_URL_INLINE_RE = re.compile(r"\[[^\]]+\]\((https?://[^)\s]+)\)")
_HEADLINE_DOWNGRADE_RE = re.compile(
    r"^\*\*(?:Yes|No|Conditional[^*]*)\*\*(?:\s*(?:\(\s*)?\[[^\]]+\](?:\s*\))?)?[ \t]*",
    re.MULTILINE,
)


class _VerifyIssue(BaseModel):
    claim: str = ""
    severity: str = "MINOR"
    source_id: str = ""
    correction: str = ""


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
    if len(draft.strip()) >= 180 and not _SRC_REF_INLINE_RE.search(draft) and not _MD_URL_INLINE_RE.search(draft):
        triggers.append("uncited_statutory_claims")

    verdict_match = _VERDICT_LINE_RE.search(draft)
    if verdict_match:
        verdict_head = verdict_match.group(1).strip().lower()
        tag = (verdict_match.group(2) or "").strip().upper()
        has_why_yes = bool(re.search(r"\*\*Why Yes\*\*", draft))
        has_why_no = bool(re.search(r"\*\*Why No\b", draft))
        if (verdict_head == "no" or tag in ("NOT PERMITTED", "NOT APPLICABLE")) and has_why_yes and not has_why_no:
            triggers.append("verdict_branch_mismatch")
        elif (verdict_head == "yes" or tag in ("PERMITTED", "APPLICABLE")) and has_why_no and not has_why_yes:
            triggers.append("verdict_branch_mismatch")

    return triggers


def _build_claim_evidence_pairs(draft: str, evidence_records: list[dict[str, Any]]) -> str:
    """Deterministically pairs drafted headline & bullet assertions with their cited evidence excerpts."""
    by_id: dict[str, dict[str, Any]] = {
        (e.get("source_id") or "").upper(): e for e in evidence_records if e.get("source_id")
    }
    by_url: dict[str, dict[str, Any]] = {
        (e.get("url") or ""): e for e in evidence_records if e.get("url")
    }
    lines: list[str] = []
    used_chars = 0
    claim_idx = 0

    for raw_line in draft.splitlines():
        line = raw_line.strip()
        if not line or line == "---" or line.startswith("> "):
            continue
        if re.match(r"^\*\*(?:Why(?:\s+Yes|\s+No[^*]*)?|Condition(?:s|\s*\([^)]*\))?|Key Statutory Exceptions)\*\*:?$", line, re.IGNORECASE):
            continue
        is_headline = bool(_VERDICT_LINE_RE.match(line))
        is_bullet = line.startswith(("- ", "* ")) or bool(re.match(r"^\d+\.\s+", line))
        if not is_headline and not is_bullet and len(line) < 25:
            continue

        claim_idx += 1
        src_ids = list(dict.fromkeys(m.upper() for m in _SRC_REF_INLINE_RE.findall(line)))
        for u in _MD_URL_INLINE_RE.findall(line):
            rec = by_url.get(u)
            if rec and rec.get("source_id"):
                sid = str(rec["source_id"]).upper()
                if sid not in src_ids:
                    src_ids.append(sid)

        if is_headline:
            entry = f"- Claim {claim_idx} [HEADLINE]: {line[:220]}"
        elif src_ids:
            passages = []
            for sid in src_ids[:2]:
                rec = by_id.get(sid)
                if rec:
                    snippet = (rec.get("excerpt") or "").strip().replace("\n", " ")[:280]
                    passages.append(f"{sid} ({rec.get('effective_date') or rec.get('document_date') or 'date n/a'}): {snippet}")
            joined = " | ".join(passages) if passages else "Unresolved SRC ID"
            entry = f"- Claim {claim_idx} [{', '.join(src_ids)}]: {line[:280]}\n  Passage: {joined}"
        else:
            entry = f"- Claim {claim_idx} [UNCITED]: {line[:280]}\n  Passage: NONE (check strictly against Retrieved Evidence)"

        if lines and used_chars + len(entry) > _MAX_VERIFY_CLAIM_MAP_CHARS:
            break
        lines.append(entry)
        used_chars += len(entry)
        if claim_idx >= 8:
            break

    return "\n".join(lines) if lines else "- No structured claims extracted."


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
        date_hint = e.get("effective_date") or e.get("document_date") or ""
        date_meta = f", {date_hint}" if date_hint else ""
        block = f"[{e.get('source_id')}] ({e.get('source_tier')}{date_meta}) {e.get('title')}: {excerpt}"
        if blocks and used + len(block) > _MAX_VERIFY_EVIDENCE_TOTAL_CHARS:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


def _format_audit_banner(status: str, issues: list[_VerifyIssue], downgraded: bool = False) -> str:
    relevant = [
        i for i in issues if (i.severity or "").upper() == "CRITICAL" or status == "FAIL"
    ] or issues[:2]
    heading = (
        "**Verification Audit Alert**: Headline verdict downgraded pending verification against retrieved sources:"
        if downgraded
        else "**Verification Audit Alert**: Cross-check flagged potential discrepancy against retrieved sources:"
    )
    lines = [heading]
    for issue in relevant[:3]:
        src = f" ({issue.source_id})" if issue.source_id else ""
        lines.append(f"- **Claim**: {issue.claim.strip()} → **Correction{src}**: {issue.correction.strip()}")
    return "\n\n---\n> " + "\n> ".join(lines)


def _downgrade_verdict_to_unverified(report_text: str, status: str, issues: list[_VerifyIssue]) -> str:
    """Replaces any categorical Yes/No/Conditional headline with Further Verification Required and attaches audit details."""
    clean = (report_text or "").strip()
    if _HEADLINE_DOWNGRADE_RE.match(clean):
        clean = _HEADLINE_DOWNGRADE_RE.sub("**Further Verification Required**", clean, count=1)
    elif not clean.startswith("**Further Verification Required**"):
        clean = f"**Further Verification Required**\n\n{clean}"
    if "Verification Audit Alert" not in clean:
        clean = clean.rstrip() + _format_audit_banner(status, issues, downgraded=True)
    return clean


async def _run_verify_llm(
    factory: Any,
    effective_query: str,
    draft_text: str,
    evidence_records: list[dict[str, Any]],
    evidence_text: str,
    current_date: str,
    current_fy: str,
    preceding_fy: str,
) -> _VerifySchema:
    claim_map = _build_claim_evidence_pairs(draft_text, evidence_records)
    prompt = VERIFY_ANSWER_PROMPT.format(
        current_date=current_date,
        current_fy=current_fy,
        preceding_fy=preceding_fy,
        query=effective_query,
        advisory=draft_text[:3500],
        claim_map=claim_map,
        evidence=evidence_text,
    )
    if "qwen3" in (factory.model_name or "").lower():
        prompt = f"/no_think\n{prompt}"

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
    return _VerifySchema.model_validate(_extract_json_object(raw_text))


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
        current_date_str, current_fy, preceding_fy = get_indian_fiscal_calendar()

        try:
            parsed = await _run_verify_llm(
                factory=factory,
                effective_query=effective_query,
                draft_text=draft,
                evidence_records=state.evidence_records,
                evidence_text=evidence_text,
                current_date=current_date_str,
                current_fy=current_fy,
                preceding_fy=preceding_fy,
            )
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
        rechecked = False
        downgraded = False
        initial_status = status_upper
        final_issues = list(parsed.issues)
        has_critical = any((i.severity or "").upper() == "CRITICAL" for i in parsed.issues)

        if (status_upper == "FAIL" or has_critical) and parsed.issues:
            if settings.VERIFY_AUTO_REPAIR and llm_factory.is_configured():
                try:
                    repair_notes = "\n".join(
                        f"- {i.claim} -> {i.correction} ({i.source_id})"
                        for i in parsed.issues
                    )
                    repair_prompt = (
                        "Revise ONLY the flagged errors in the advisory below using the corrections "
                        "and Retrieved Evidence. Keep answers brief, tag-free (no [PERMITTED]/[APPLICABLE] tags), "
                        "and cite exact [Citation](SRC-XXX) links.\n\n"
                        f"Today: {current_date_str} ({current_fy}, preceding {preceding_fy})\n"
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
                    logger.warning(f"Verification auto-repair failed; downgrading verdict: {repair_err}")

            if repaired:
                try:
                    recheck_parsed = await _run_verify_llm(
                        factory=factory,
                        effective_query=effective_query,
                        draft_text=updated_report,
                        evidence_records=state.evidence_records,
                        evidence_text=evidence_text,
                        current_date=current_date_str,
                        current_fy=current_fy,
                        preceding_fy=preceding_fy,
                    )
                    rechecked = True
                    recheck_status = (recheck_parsed.status or "PASS").strip().upper()
                    if recheck_status not in ("PASS", "WARN", "FAIL"):
                        recheck_status = "WARN" if recheck_parsed.issues else "PASS"
                    recheck_critical = any((i.severity or "").upper() == "CRITICAL" for i in recheck_parsed.issues)
                    if recheck_status == "FAIL" or recheck_critical:
                        status_upper = "FAIL"
                        final_issues = list(recheck_parsed.issues) or final_issues
                        updated_report = _downgrade_verdict_to_unverified(updated_report, status_upper, final_issues)
                        downgraded = True
                    else:
                        status_upper = recheck_status
                        final_issues = list(recheck_parsed.issues)
                except Exception as recheck_err:
                    logger.warning(f"Post-repair verification recheck failed; downgrading verdict: {recheck_err}")
                    status_upper = "FAIL"
                    updated_report = _downgrade_verdict_to_unverified(updated_report, status_upper, final_issues)
                    downgraded = True
            else:
                updated_report = _downgrade_verdict_to_unverified(draft, status_upper, final_issues)
                downgraded = True

        result_payload = {
            "status": status_upper,
            "initial_status": initial_status,
            "mode": mode,
            "repaired": repaired,
            "rechecked": rechecked,
            "downgraded": downgraded,
            "triggers": triggers,
            "issues": [i.model_dump() for i in final_issues],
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
            "verification_result": result_payload,
            "execution_trace": trace,
            "node_errors": errors,
        }
    finally:
        reset_log_context(tokens)
