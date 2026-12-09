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
from backend.app.llm.factory import (
    apply_qwen3_no_think_prefix,
    invoke_llm_with_streaming,
    llm_factory,
    research_llm_factory,
)
from backend.app.storage.conversations import conversation_storage
from backend.app.tools.evidence_extractor import normalize_llm_search_queries

logger = logging.getLogger(__name__)

_MAX_TARGET_SECTIONS = 6
_CALL1_MAX_WALL_CLOCK_S = 90.0


class _QueryPlanSchema(BaseModel):
    gst_topics: list[str] = Field(default_factory=list)
    financial_year: str = ""
    taxpayer_type: str = "Regular Registered Taxable Person"
    target_sections: list[str] = Field(default_factory=list)
    missing_facts: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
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


def _extract_active_exchange(messages: list[dict[str, Any]], current_query: str) -> tuple[str, str]:
    """Extracts recent exchange context only for short or follow-up queries.

    Returns (context_text, effective_query).
    """
    if not messages:
        return "None (New conversation)", current_query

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
        return "\n".join(lines), current_query

    return "None (Treat as independent new GST query)", current_query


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
        history_ctx, effective_query = _extract_active_exchange(messages, state.query)
        logger.info(
            f"Entering understand_query (query_len={len(state.query)}, history_msgs={len(messages)})"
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

        # Dedupe and cap non-blocking analytical missing_facts (0-3)
        missing_facts: list[str] = []
        seen_missing: set[str] = set()
        for mf in parsed_plan.missing_facts or []:
            mf_clean = (mf or "").strip()
            if mf_clean and mf_clean.lower() not in seen_missing:
                seen_missing.add(mf_clean.lower())
                missing_facts.append(mf_clean)
                if len(missing_facts) >= 3:
                    break

        # Normalize queries deterministically (cap at 3) and inject missing target sections/threshold cues
        raw_queries = list(parsed_plan.search_queries or [])
        if filtered_targets:
            primary_target = filtered_targets[0]
            if raw_queries and not any(primary_target.lower() in q.lower() for q in raw_queries):
                raw_queries[0] = f"{primary_target} {raw_queries[0]}"
        if (
            re.search(r"\b(?:crore|lakh|threshold|turnover|limit|e-?invoic)\b", effective_query, re.IGNORECASE)
            or any("turnover" in mf.lower() or "threshold" in mf.lower() for mf in missing_facts)
        ):
            if raw_queries and not any("notification" in q.lower() for q in raw_queries):
                raw_queries.append(f"{' '.join(filtered_targets[:1]) or 'GST'} notification threshold crore")

        clean_queries = normalize_llm_search_queries(raw_queries, max_queries=3)
        if not clean_queries:
            clean_queries = _heuristic_fallback(effective_query, current_fy).search_queries[:3]

        time_range = parsed_plan.time_range if parsed_plan.time_range in ("day", "week", "month", "year") else None

        extracted_facts = {
            "gst_topics": parsed_plan.gst_topics or ["General GST Law"],
            "financial_year": parsed_plan.financial_year or current_fy,
            "taxpayer_type": parsed_plan.taxpayer_type or "Regular Registered Taxable Person",
            "effective_query": effective_query,
        }
        assumptions = [
            f"Evaluated for {extracted_facts['financial_year']} under active Indian GST law.",
            f"Assumed taxpayer status: {extracted_facts['taxpayer_type']}.",
        ]
        for extra_a in parsed_plan.assumptions or []:
            extra_clean = (extra_a or "").strip()
            if extra_clean and extra_clean not in assumptions and len(assumptions) < 4:
                assumptions.append(extra_clean)
        research_plan = {
            "target_acts": ["CGST Act, 2017", "IGST Act, 2017"],
            "target_sections": filtered_targets,
            "target_rules": [s for s in filtered_targets if "rule" in s.lower()],
            "search_intent_queries": clean_queries,
        }

        dur = int((time.perf_counter() - t0) * 1000)
        summary = {
            "topics": extracted_facts["gst_topics"],
            "missing_facts_count": len(missing_facts),
            "queries_count": len(clean_queries),
            "time_range": time_range,
        }
        trace.append(make_trace_entry("understand_query", state.search_tier, "ok", dur, summary))
        logger.info(f"Completed understand_query in {dur}ms: {summary}")

        return {
            "current_step": "understand_query",
            "messages": messages,
            "extracted_facts": extracted_facts,
            "assumptions": assumptions,
            "missing_facts": missing_facts,
            "needs_clarification": False,
            "clarification_prompt": None,
            "research_plan": research_plan,
            "search_queries": clean_queries,
            "search_time_range": time_range,
            "execution_trace": trace,
            "node_errors": errors,
        }
    finally:
        reset_log_context(tokens)
