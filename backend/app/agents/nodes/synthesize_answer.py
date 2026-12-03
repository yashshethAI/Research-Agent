from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from backend.app.agents.advisory_renderer import StructuredAdvisory, render_advisory
from backend.app.agents.prompts import (
    FREE_TEXT_GST_LEGAL_REASONING_PROMPT,
    GST_RESEARCHER_SYSTEM_PROMPT,
    UNIFIED_GST_LEGAL_REASONING_PROMPT,
)
from backend.app.agents.state import ResearchState
from backend.app.core.config import settings
from backend.app.core.logging_utils import (
    make_node_error,
    make_trace_entry,
    reset_log_context,
    set_log_context,
    strip_thinking_tags,
)
from backend.app.llm.factory import invoke_llm_with_streaming, llm_factory

logger = logging.getLogger(__name__)

_MAX_PROMPT_EXCERPT_CHARS = 1000
_MAX_PROMPT_EVIDENCE_TOTAL_CHARS = 9000

_PREAMBLE_PATTERNS = (
    re.compile(r"^(?:Based on|According to|After reviewing|From) the (?:retrieved|provided|above) (?:evidence|sources|documents)[^.\n]*[.:]\s*\n+", re.IGNORECASE),
    re.compile(r"^(?:Here is|Below is) (?:the|a clear|an) [^\n]*advisory[^\n]*:\s*\n+", re.IGNORECASE),
)


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned, _ = strip_thinking_tags(text)
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    raise ValueError("No JSON object found in Call #2 response")


def _parse_structured_advisory(raw_text: str) -> StructuredAdvisory:
    return StructuredAdvisory.model_validate(_extract_json_object(raw_text))


def _clean_advisory_preamble(text: str) -> str:
    """Strips boilerplate LLM opening lines while preserving substantive bullets/verdicts."""
    cleaned = (text or "").strip()
    for pat in _PREAMBLE_PATTERNS:
        candidate = pat.sub("", cleaned, count=1).strip()
        if candidate:
            cleaned = candidate
    return cleaned


def _prioritize_evidence_for_llm(evidence: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    tier_rank = {"official": 0, "verified_secondary": 1, "unverified_fallback": 2}
    fetch_rank = {"fetched": 0, "spa_shell": 1, "snippet_only": 2}
    ordered = sorted(
        evidence,
        key=lambda e: (
            fetch_rank.get(e.get("fetch_status", "snippet_only"), 3),
            -float(e.get("relevance") or 0.0),
            tier_rank.get(e.get("source_tier", "unverified_fallback"), 3),
            1 if "content-page/explore-" in (e.get("url") or "").lower() else 0,
        ),
    )

    unique: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for item in ordered:
        ckey = item.get("canonical_key") or ""
        hkey = item.get("sha256_hash") or ""
        dedup_key = ckey or (hkey if hkey and not hkey.startswith("snippet-") else "")
        if dedup_key:
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


async def synthesize_answer_node(state: ResearchState) -> dict[str, Any]:
    """Node 3: Formats setup/clarification responses or synthesizes plain-English bulleted advisory (LLM Call #2)."""
    t0 = time.perf_counter()
    tokens = set_log_context(
        conversation_id=state.conversation_id,
        research_id=state.research_id,
        node="synthesize_answer",
        tier=state.search_tier,
    )
    errors = list(state.node_errors)
    trace = list(state.execution_trace)

    try:
        if state.llm_unconfigured_guidance:
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("synthesize_answer", state.search_tier, "unconfigured", dur))
            return {
                "current_step": "synthesize_answer",
                "final_report": state.llm_unconfigured_guidance,
                "execution_trace": trace,
            }

        if state.needs_clarification and state.clarification_prompt:
            missing_block = "\n".join(f"- {m}" for m in state.missing_facts) if state.missing_facts else ""
            clarification_response = (
                "### Clarification Needed Before Final GST Advisory\n\n"
                "To give you an accurate answer under the right statutory provision, please confirm:\n\n"
                f"{state.clarification_prompt}\n"
                + (f"\n**Missing details identified:**\n{missing_block}\n" if missing_block else "")
                + "\n*Reply with these details to get a tailored advisory, or ask a new GST question directly to start a fresh topic.*"
            ).strip()
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("synthesize_answer", state.search_tier, "clarification", dur))
            return {
                "current_step": "synthesize_answer",
                "final_report": clarification_response,
                "execution_trace": trace,
            }

        if not llm_factory.is_configured():
            msg = "Error: LLM endpoint is not configured. Please check your `.env` configuration."
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("synthesize_answer", state.search_tier, "error", dur, error=msg))
            return {
                "current_step": "synthesize_answer",
                "final_report": msg,
                "execution_trace": trace,
            }

        # Zero-evidence hallucination guard: never let <26B models guess GST law with 0 retrieved sources
        if not state.evidence_records:
            tiers_tried = ", ".join(state.attempted_tiers) if state.attempted_tiers else state.search_tier
            retrieval_errors = [e for e in errors if e.get("node") == "retrieve_evidence"]
            err_lines = [
                f"- `{e.get('substep')}` ({e.get('error_type')}): {e.get('detail')}"
                for e in retrieval_errors
            ]
            err_section = (
                "\n\n**Retrieval Diagnostics:**\n" + "\n".join(err_lines[:5])
                if err_lines
                else ""
            )
            searxng_offline = any(
                e.get("error_type") == "SearchServiceUnavailableError" for e in retrieval_errors
            ) or ("Failed to reach SearXNG" in (state.error_message or ""))
            if searxng_offline:
                suggested_action = (
                    f"- **Suggested Action**: SearXNG could not be reached at `{settings.SEARXNG_BASE_URL}`. "
                    "Ensure Docker Desktop and the `searxng` container are running (`docker start searxng`), "
                    "verify `/api/v1/health` shows Search Ready, and retry your query."
                )
            else:
                suggested_action = (
                    "- **Suggested Action**: Check SearXNG engine availability (wait ~1–2 minutes if upstream engines "
                    "hit CAPTCHA/rate limits), retry the query, or enable `ALLOW_UNVERIFIED_FALLBACK=true` in `.env` "
                    "if testing open-web fallback."
                )
            no_evidence_report = (
                "[FURTHER VERIFICATION REQUIRED]\n\n"
                f"No verifiable GST sources could be retrieved across tier(s): `{tiers_tried}`.\n\n"
                "- **Why no answer was generated**: Answering without retrieved official or secondary sources risks hallucinating GST rates, notifications, or court rulings.\n"
                f"{suggested_action}"
                f"{err_section}"
            )
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("synthesize_answer", state.search_tier, "no_evidence", dur))
            return {
                "current_step": "synthesize_answer",
                "final_report": no_evidence_report,
                "execution_trace": trace,
                "node_errors": errors,
            }

        # Cap evidence to protect <26B model attention window
        selected_evidence = _prioritize_evidence_for_llm(
            state.evidence_records or [],
            limit=settings.MAX_EVIDENCE_SOURCES_FOR_LLM,
        )

        evidence_blocks: list[str] = []
        used_chars = 0
        for e in selected_evidence:
            raw_excerpt = (e.get("excerpt") or "").strip()
            clipped_excerpt = raw_excerpt[:_MAX_PROMPT_EXCERPT_CHARS].strip()
            block = (
                f"- Source ID: {e.get('source_id')}\n"
                f"  Tier: {e.get('source_tier')} | Fetch Status: {e.get('fetch_status')} | Verified: {e.get('verified')}\n"
                f"  Title: {e.get('title')}\n"
                f"  Authority: {e.get('authority')}\n"
                f"  Provisions: {e.get('section_or_rule')}\n"
                f"  URL: {e.get('url')}\n"
                f"  Excerpt:\n  \"\"\"{clipped_excerpt}\"\"\"\n"
            )
            if evidence_blocks and used_chars + len(block) > _MAX_PROMPT_EVIDENCE_TOTAL_CHARS:
                break
            evidence_blocks.append(block)
            used_chars += len(block)

        evidence_str = (
            "\n".join(evidence_blocks)
            if evidence_blocks
            else "No external sources could be retrieved. State clearly what statutory provisions require verification."
        )

        facts_summary = (
            f"Facts:\n{json.dumps(state.extracted_facts, indent=2)}\n\n"
            f"Assumptions:\n{json.dumps(state.assumptions, indent=2)}"
        )

        ist_tz = timezone(timedelta(hours=5, minutes=30))
        now = datetime.now(ist_tz)
        current_date_str = now.strftime("%d %B %Y")
        current_year = now.year
        current_fy = f"FY {current_year}-{str(current_year + 1)[-2:]}" if now.month >= 4 else f"FY {current_year - 1}-{str(current_year)[-2:]}"
        preceding_fy = f"FY {current_year - 1}-{str(current_year)[-2:]}" if now.month >= 4 else f"FY {current_year - 2}-{str(current_year - 1)[-2:]}"

        effective_query = (state.extracted_facts or {}).get("effective_query") or state.query
        prompt = UNIFIED_GST_LEGAL_REASONING_PROMPT.format(
            current_date=current_date_str,
            current_fy=current_fy,
            preceding_fy=preceding_fy,
            query=effective_query,
            facts=facts_summary,
            evidence=evidence_str,
        )

        try:
            messages = [
                SystemMessage(content=GST_RESEARCHER_SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ]
            llm = llm_factory.get_chat_model()
            raw_content = await invoke_llm_with_streaming(llm, messages)
            content_text, think_chars = strip_thinking_tags(raw_content)
            if think_chars:
                logger.info(f"Stripped {think_chars} chars of <think> tags from Call #2 response")

            structured_model: StructuredAdvisory | None = None
            parse_err: Exception | None = None
            try:
                structured_model = _parse_structured_advisory(content_text)
            except Exception as err1:
                parse_err = err1
                logger.warning(
                    f"Call #2 structured JSON parse failed ({err1}); retrying once with reasoning_effort='none'."
                )
                try:
                    retry_llm = llm_factory.get_chat_model(reasoning_effort="none")
                except TypeError:
                    retry_llm = llm_factory.get_chat_model()
                retry_raw = await invoke_llm_with_streaming(retry_llm, messages)
                retry_text, retry_think_chars = strip_thinking_tags(retry_raw)
                if retry_think_chars:
                    logger.info(f"Stripped {retry_think_chars} chars of <think> tags from Call #2 retry response")
                if retry_text.strip():
                    content_text = retry_text
                try:
                    structured_model = _parse_structured_advisory(content_text)
                    parse_err = None
                except Exception as err2:
                    parse_err = err2

            structured_dict: dict[str, Any] | None = None
            if structured_model is not None:
                structured_dict = structured_model.model_dump()
                content_text = render_advisory(structured_dict)
            else:
                if parse_err is not None:
                    logger.warning(f"Call #2 JSON retry failed; falling back to free-text path: {parse_err}")
                    errors.append(make_node_error("synthesize_answer", "json_parse", parse_err))

                if content_text.lstrip().startswith("{"):
                    fallback_prompt = FREE_TEXT_GST_LEGAL_REASONING_PROMPT.format(
                        current_date=current_date_str,
                        current_fy=current_fy,
                        preceding_fy=preceding_fy,
                        query=effective_query,
                        facts=facts_summary,
                        evidence=evidence_str,
                    )
                    try:
                        fb_llm = llm_factory.get_chat_model(reasoning_effort="none")
                    except TypeError:
                        fb_llm = llm_factory.get_chat_model()
                    fb_raw = await invoke_llm_with_streaming(
                        fb_llm,
                        [
                            SystemMessage(content=GST_RESEARCHER_SYSTEM_PROMPT),
                            HumanMessage(content=fallback_prompt),
                        ],
                    )
                    fb_text, _ = strip_thinking_tags(fb_raw)
                    if fb_text.strip():
                        content_text = fb_text

                if not content_text.strip():
                    raise RuntimeError("LLM returned empty response (reasoning likely exhausted max_tokens)")

                content_text = _clean_advisory_preamble(content_text)

            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry(
                "synthesize_answer",
                state.search_tier,
                "ok",
                dur,
                {
                    "llm_sources": len(selected_evidence),
                    "output_chars": len(content_text),
                    "structured": structured_dict is not None,
                },
            ))
            return {
                "current_step": "synthesize_answer",
                "final_report": content_text,
                "structured_advisory": structured_dict,
                "execution_trace": trace,
                "node_errors": errors,
            }
        except Exception as e:
            logger.error(f"LLM Call #2 inference failed: {e}", exc_info=True)
            errors.append(make_node_error("synthesize_answer", "llm_call", e, llm_factory.base_url or ""))
            error_report = (
                "### Error Generating GST Advisory\n\n"
                f"Failed contacting LLM endpoint (`{llm_factory.model_name}` at `{llm_factory.base_url}`):\n"
                f"- `{type(e).__name__}: {e!s}`\n\n"
                "Check backend logs or `research_sessions/{id}/metadata.json` for exact details."
            )
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("synthesize_answer", state.search_tier, "error", dur, error=str(e)))
            return {
                "current_step": "synthesize_answer",
                "final_report": error_report,
                "error_message": str(e),
                "execution_trace": trace,
                "node_errors": errors,
            }
    finally:
        reset_log_context(tokens)
