from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from backend.app.agents.prompts import QUERY_UNDERSTANDING_PROMPT
from backend.app.agents.state import ResearchState
from backend.app.core.logging_utils import (
    make_node_error,
    make_trace_entry,
    reset_log_context,
    set_log_context,
    strip_thinking_tags,
)
from backend.app.knowledge.store import normalize_transaction_date
from backend.app.llm.factory import (
    apply_qwen3_no_think_prefix,
    invoke_llm_with_streaming,
    llm_factory,
    research_llm_factory,
)
from backend.app.storage.conversations import conversation_storage
from backend.app.tools.calculators import run_deterministic_calculators
from backend.app.tools.evidence_extractor import normalize_llm_search_queries

logger = logging.getLogger(__name__)

_MAX_TARGET_SECTIONS = 6
_CALL1_MAX_WALL_CLOCK_S = 90.0

_DATE_SPAN_RE = re.compile(
    r"\b(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(?:January|February|March|April|May|June|July|August|September|October|November|December),?\s+20\d{2}\b"
    r"|\b20\d{2}-\d{2}-\d{2}\b",
    re.IGNORECASE,
)


def _extract_transaction_dates(query: str) -> list[str]:
    """Deterministically extracts normalized ISO transaction dates/periods mentioned in query."""
    found: list[str] = []
    for raw in _DATE_SPAN_RE.findall(query or ""):
        iso = normalize_transaction_date(raw)
        if iso and iso not in found:
            found.append(iso)
    return found


def _infer_gst_category(query: str, topics: list[str]) -> str:
    """Deterministically classifies query into a bounded GST category slice."""
    blob = f"{query} {' '.join(topics or [])}".lower()
    if any(k in blob for k in ("aggregate turnover", "registration", "section 22", "section 23", "section 24", "34/2023", "37/2023")):
        return "registration"
    if any(k in blob for k in ("time of supply", "advance", "receipt voucher", "voucher", "66/2017", "section 12(", "section 13(2)", "section 14", "removal")):
        return "time_of_supply"
    if any(k in blob for k in ("reverse charge", "rcm", "director", "advocate", "legal service", "13/2017", "140/10/2020")):
        return "rcm"
    if any(k in blob for k in ("place of supply", "intermediary", "13(8)(b)", "intra-state", "inter-state", "export of service")):
        return "place_of_supply_export"
    if any(k in blob for k in ("composite supply", "mixed supply", "principal supply", "section 8(", "gift hamper")):
        return "composite_mixed"
    if any(k in blob for k in ("input tax credit", "itc", "16(2)", "16(4)", "17(5)", "rule 37", "37a", "instalment", "lots")):
        return "itc"
    if any(k in blob for k in ("e-invoic", "einvoic", "irn", "rule 48(4)", "e-way")):
        return "e_invoice_eway_bill"
    if any(k in blob for k in ("gstr-1", "gstr-3b", "gstr-8", "rule 59", "rule 61", "rule 67", "tcs", "nil return")):
        return "returns_tcs"
    if any(k in blob for k in ("discount", "15(3)", "valuation", "rule 35", "inclusive")):
        return "valuation"
    if any(k in blob for k in ("refund", "lut", "rule 96a", "rule 89", "section 54")):
        return "refunds_disputes"
    return "general"


class _QueryPlanSchema(BaseModel):
    gst_topics: list[str] = Field(default_factory=list)
    financial_year: str = ""
    taxpayer_type: str = "Regular Registered Taxable Person"
    target_sections: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str = ""
    missing_facts: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    time_range: str | None = None


def _current_ist_calendar() -> tuple[str, str]:
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist_tz)
    date_str = now.strftime("%d %B %Y")
    fy = f"FY {now.year}-{str(now.year + 1)[-2:]}" if now.month >= 4 else f"FY {now.year - 1}-{str(now.year)[-2:]}"
    return date_str, fy


def _extract_json_from_text(text: str) -> dict[str, Any]:
    cleaned, _ = strip_thinking_tags(text)
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    raise ValueError("No JSON object found in LLM response")


def _heuristic_fallback(query: str, current_fy: str) -> _QueryPlanSchema:
    """Fallback extraction when LLM JSON fails or transport errors occur."""
    sections = re.findall(r"(?:Section|Sec\.?)\s*(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)", query, re.IGNORECASE)
    rules = re.findall(r"(?:Rule|R\.)\s*(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)", query, re.IGNORECASE)
    targets = [f"Section {s}" for s in dict.fromkeys(sections)] + [f"Rule {r}" for r in dict.fromkeys(rules)]

    fy_match = re.search(r"\b(?:FY\s*)?20\d{2}[-–/]\d{2,4}\b", query, re.IGNORECASE)
    fy = fy_match.group(0) if fy_match else current_fy

    q_clean = re.sub(r"[^\w\s()\-/]", " ", query).strip()
    keywords = " ".join(q_clean.split()[:8])
    litigation_signals = bool(
        re.search(
            r"\b(?:court|tribunal|gstat|cestat|appeal|writ|stay|challenge|ultra\s+vires|validity|precedent|"
            r"negative\s+blocking|general\s+clauses|saving\s+clause|omission\s+of|executive\s+notification|"
            r"legislative\s+amendment|drc-03)\b",
            query,
            re.IGNORECASE,
        )
    )
    third_query = (
        f"{' '.join(targets[:2]) or keywords} High Court Supreme Court GSTAT GST"
        if litigation_signals
        else f"{' '.join(targets[:2]) or keywords} CBIC notification threshold effective date"
    )
    queries = [
        f"{keywords} CGST IGST statutory provision",
        f"{' '.join(targets[:2]) or keywords} CBIC circular notification",
        third_query,
    ]
    time_range = "year" if re.search(r"\b(?:latest|recent|this\s+year|2026)\b", query, re.IGNORECASE) else None

    return _QueryPlanSchema(
        gst_topics=targets[:3] or ["GST Statutory Provision"],
        financial_year=fy,
        target_sections=targets,
        search_queries=normalize_llm_search_queries(queries, max_queries=3),
        time_range=time_range,
    )


_CLARIFY_REPLY_PREFIX_RE = re.compile(
    r"^\s*(?:yes|no|yeah|nope|it\s+is|it's|we\s+are|they\s+are|generally|"
    r"both|neither|for\b|on\b|filed\b|the\s+(?:vehicle|machinery|company|client)|"
    r"regular|composition|taxable|exempt|passenger|commercial)\b",
    re.IGNORECASE,
)
_CLARIFY_GENERIC_TOKENS = frozenset({
    "lakh", "crore", "worth", "amount", "taxpayer", "company", "client", "business",
    "goods", "services", "supply", "supplies", "government", "india", "eligible",
    "claim", "claimed", "credit", "section", "rule", "under", "what", "which",
    "when", "where", "does", "that", "this", "with", "from", "have", "been",
    "applicable", "clarification", "needed", "before", "final", "advisory",
    "please", "confirm", "missing", "details", "identified", "accurate", "answer",
})


def _is_clarification_reply(current_query: str, root_query: str, clarification_text: str) -> bool:
    """Distinguishes an answer to a clarification prompt from an unrelated new GST question."""
    q = (current_query or "").strip()
    if not q:
        return False
    if _CLARIFY_REPLY_PREFIX_RE.match(q):
        return True
    words = q.split()
    if len(words) <= 7 and not q.endswith("?"):
        return True

    prior_tokens = {
        tok for tok in re.findall(r"[a-z0-9]{4,}", f"{root_query} {clarification_text}".lower())
        if tok not in _CLARIFY_GENERIC_TOKENS
    }
    curr_tokens = {
        tok for tok in re.findall(r"[a-z0-9]{4,}", q.lower())
        if tok not in _CLARIFY_GENERIC_TOKENS
    }
    return bool(prior_tokens & curr_tokens)


def _extract_active_exchange(messages: list[dict[str, Any]], current_query: str) -> tuple[str, str, bool]:
    """Isolates only the active clarification chain (preventing prior unrelated topics from bleeding in).

    Returns (context_text, effective_query, already_clarified).
    """
    if not messages:
        return "None (New conversation)", current_query, False

    last_msg = messages[-1]
    if last_msg.get("role") == "assistant" and last_msg.get("metadata", {}).get("needs_clarification"):
        # Walk backwards across the contiguous clarification chain until we hit a non-clarification assistant answer
        chain: list[dict[str, Any]] = []
        for msg in reversed(messages):
            role = msg.get("role")
            is_clar = bool(msg.get("metadata", {}).get("needs_clarification"))
            if role == "assistant" and not is_clar:
                break
            chain.append(msg)
        chain.reverse()

        user_parts = [m.get("content", "").strip() for m in chain if m.get("role") == "user" and m.get("content")]
        root_query = user_parts[0] if user_parts else ""
        clar_text = last_msg.get("content") or ""

        if _is_clarification_reply(current_query, root_query, clar_text):
            followups = [*user_parts[1:], current_query.strip()]
            effective_query = (
                f"{root_query} (Clarification details: {'; '.join(p for p in followups if p)})"
                if root_query
                else current_query
            )
            lines = [
                f"{(m.get('role') or 'user').upper()}: {(m.get('content') or '').strip().replace(chr(10), ' ')[:400]}"
                for m in chain[-6:]
            ]
            return "\n".join(lines), effective_query, True

        return "None (User started a new independent GST topic)", current_query, False

    # Follow-up question: pass recent exchange context when query is short or uses follow-up phrasing
    is_short_or_followup = len(current_query.split()) <= 12 or bool(
        re.match(
            r"^\s*(?:what\s+if|what\s+about|how\s+about|and\s+(?:if|for|what)|in\s+that\s+case|same\s+for)\b",
            current_query,
            re.IGNORECASE,
        )
    )
    if is_short_or_followup and len(messages) >= 2:
        recent = messages[-4:]
        lines = [
            f"{(m.get('role') or 'user').upper()}: {(m.get('content') or '').strip().replace(chr(10), ' ')[:400]}"
            for m in recent
        ]
        return "\n".join(lines), current_query, False

    return "None (Treat as independent new GST query)", current_query, False


async def understand_query_node(state: ResearchState) -> dict[str, Any]:
    """Node 1: Loads conversation history and executes dynamic LLM query understanding + planning."""
    t0 = time.perf_counter()
    tokens = set_log_context(
        conversation_id=state.conversation_id,
        research_id=state.research_id,
        node="understand_query",
        tier=state.search_tier,
    )
    errors = list(state.node_errors)
    trace = list(state.execution_trace)

    try:
        # 1. Load persisted conversation history
        messages = list(state.messages)
        if state.conversation_id and not messages:
            try:
                messages = conversation_storage.get_conversation(state.conversation_id)
            except Exception as e:
                logger.warning(f"Failed loading conversation history: {e}")
                errors.append(make_node_error("understand_query", "load_history", e, state.conversation_id))

        # 2. Short-circuit cleanly if LLM is unconfigured
        if not llm_factory.is_configured() or not research_llm_factory.is_configured():
            guidance = (
                "### ⚖️ GST PRACTICE COPILOT — INFERENCE SETUP REQUIRED\n\n"
                "The legal research agent is running, but no active OpenAI-compatible LLM endpoint is configured.\n\n"
                "1. Open `.env` in the project root and set `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` (or Basic Auth if needed).\n"
                "2. Restart the backend or resend your query once your model server is running."
            )
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("understand_query", state.search_tier, "unconfigured", dur, {"history_len": len(messages)}))
            return {
                "current_step": "understand_query",
                "messages": messages,
                "llm_unconfigured_guidance": guidance,
                "final_report": guidance,
                "execution_trace": trace,
                "node_errors": errors,
            }

        date_str, current_fy = _current_ist_calendar()
        history_ctx, effective_query, already_clarified = _extract_active_exchange(messages, state.query)
        logger.info(
            f"Entering understand_query (query_len={len(state.query)}, history_msgs={len(messages)}, already_clarified={already_clarified})"
        )

        # 3. Call LLM #1 via research_llm_factory (disabling heavy <think> overhead on qwen3 planners)
        parsed_plan: _QueryPlanSchema | None = None
        prompt = QUERY_UNDERSTANDING_PROMPT.format(
            current_date=date_str,
            current_fy=current_fy,
            context=history_ctx,
            query=effective_query,
        )
        prompt = apply_qwen3_no_think_prefix(prompt, research_llm_factory.model_name)

        try:
            llm = research_llm_factory.get_chat_model()
            call_timeout = min(float(research_llm_factory.timeout), _CALL1_MAX_WALL_CLOCK_S)
            raw_text = await asyncio.wait_for(
                invoke_llm_with_streaming(
                    llm,
                    [
                        SystemMessage(content="Return valid JSON only. No explanations outside JSON."),
                        HumanMessage(content=prompt),
                    ],
                ),
                timeout=call_timeout,
            )
            cleaned_text, think_chars = strip_thinking_tags(raw_text)
            if think_chars:
                logger.info(f"Stripped {think_chars} chars of <think> tags from Call #1 response")

            try:
                raw_json = _extract_json_from_text(cleaned_text)
                parsed_plan = _QueryPlanSchema.model_validate(raw_json)
            except Exception as parse_err:
                logger.warning(f"LLM Call #1 JSON parse failed; falling back to heuristics: {parse_err}")
                errors.append(make_node_error("understand_query", "json_parse", parse_err))
        except Exception as llm_err:
            logger.error(f"LLM Call #1 transport/inference error: {llm_err}", exc_info=True)
            errors.append(make_node_error("understand_query", "llm_call", llm_err, research_llm_factory.base_url or ""))

        if parsed_plan is None:
            parsed_plan = _heuristic_fallback(effective_query, current_fy)

        # Enforce one-shot clarification guard and prevent empty-prompt fallthrough
        needs_clarification = bool(parsed_plan.needs_clarification) and not already_clarified
        missing_facts = [m.strip() for m in parsed_plan.missing_facts if m and m.strip()] if needs_clarification else []
        clarification_prompt = (parsed_plan.clarification_question or "").strip() if needs_clarification else ""
        if needs_clarification and not clarification_prompt:
            if missing_facts:
                clarification_prompt = "\n".join(f"- Please clarify: {fact}" for fact in missing_facts[:2])
            else:
                needs_clarification = False

        # Strip hallucinated Notification/Circular numbers and cap/dedupe to block enumeration loops
        query_lower = effective_query.lower()
        filtered_targets: list[str] = []
        seen_targets: set[str] = set()
        for t in parsed_plan.target_sections:
            t_clean = t.strip()
            if not t_clean:
                continue
            if ("notification" in t_clean.lower() or "circular" in t_clean.lower()) and not any(
                num in query_lower for num in re.findall(r"\d+/\d{4}", t_clean)
            ):
                continue
            target_key = t_clean.lower()
            if target_key in seen_targets:
                continue
            seen_targets.add(target_key)
            filtered_targets.append(t_clean)
            if len(filtered_targets) >= _MAX_TARGET_SECTIONS:
                break

        if re.search(r"\b(?:eco|e-commerce)\b", query_lower):
            for eco_target in ("Section 24(ix)", "Notification 34/2023-CT", "Notification 37/2023-CT"):
                if eco_target.lower() not in seen_targets and len(filtered_targets) < _MAX_TARGET_SECTIONS:
                    seen_targets.add(eco_target.lower())
                    filtered_targets.append(eco_target)

        if needs_clarification:
            clean_queries: list[str] = []
        else:
            # Normalize queries deterministically (cap at 3) and inject missing target sections/threshold cues
            raw_queries = list(parsed_plan.search_queries or [])
            if filtered_targets:
                primary_target = filtered_targets[0]
                if raw_queries and not any(primary_target.lower() in q.lower() for q in raw_queries):
                    raw_queries[0] = f"{primary_target} {raw_queries[0]}"
            if re.search(r"\b(?:crore|lakh|threshold|turnover|limit|e-?invoic)\b", effective_query, re.IGNORECASE):
                if raw_queries and not any("notification" in q.lower() for q in raw_queries):
                    raw_queries.append(f"{' '.join(filtered_targets[:1]) or 'GST'} notification threshold crore")

            clean_queries = normalize_llm_search_queries(raw_queries, max_queries=3)
            if not clean_queries:
                clean_queries = _heuristic_fallback(effective_query, current_fy).search_queries[:3]

        time_range = parsed_plan.time_range if parsed_plan.time_range in ("day", "week", "month", "year") else None

        extracted_facts = {
            "gst_topics": parsed_plan.gst_topics or ["General GST Law"],
            "gst_category": _infer_gst_category(effective_query, parsed_plan.gst_topics),
            "financial_year": parsed_plan.financial_year or current_fy,
            "transaction_dates": _extract_transaction_dates(effective_query),
            "taxpayer_type": parsed_plan.taxpayer_type or "Regular Registered Taxable Person",
            "effective_query": effective_query,
        }
        try:
            calculated_metrics = run_deterministic_calculators(effective_query, extracted_facts)
        except Exception as calc_err:
            logger.warning(f"Deterministic calculator extraction failed non-fatally: {calc_err}")
            errors.append(make_node_error("understand_query", "calculators", calc_err))
            calculated_metrics = []
        tx_dates = extracted_facts["transaction_dates"]
        assumptions = [
            (
                f"Transaction/comparison date(s) extracted: {', '.join(tx_dates)}."
                if tx_dates
                else f"No explicit transaction date stated; evaluated against {extracted_facts['financial_year']} with date-boundary caveats where law changed."
            ),
            f"Assumed taxpayer status: {extracted_facts['taxpayer_type']}.",
        ]
        research_plan = {
            "target_acts": ["CGST Act, 2017", "IGST Act, 2017"],
            "target_sections": filtered_targets,
            "target_rules": [s for s in filtered_targets if "rule" in s.lower()],
            "search_intent_queries": clean_queries,
            "gst_category": extracted_facts["gst_category"],
            "transaction_dates": tx_dates,
        }

        dur = int((time.perf_counter() - t0) * 1000)
        summary = {
            "topics": extracted_facts["gst_topics"],
            "category": extracted_facts["gst_category"],
            "transaction_dates": tx_dates,
            "needs_clarification": needs_clarification,
            "queries_count": len(clean_queries),
            "calculators_run": len(calculated_metrics),
            "time_range": time_range,
        }
        trace.append(make_trace_entry("understand_query", state.search_tier, "ok", dur, summary))
        logger.info(f"Completed understand_query in {dur}ms: {summary}")

        return {
            "current_step": "understand_query",
            "messages": messages,
            "gst_category": extracted_facts["gst_category"],
            "transaction_dates": tx_dates,
            "extracted_facts": extracted_facts,
            "assumptions": assumptions,
            "missing_facts": missing_facts,
            "needs_clarification": needs_clarification,
            "clarification_prompt": clarification_prompt or None,
            "calculated_metrics": calculated_metrics,
            "research_plan": research_plan,
            "search_queries": clean_queries,
            "search_time_range": time_range,
            "execution_trace": trace,
            "node_errors": errors,
        }
    finally:
        reset_log_context(tokens)
