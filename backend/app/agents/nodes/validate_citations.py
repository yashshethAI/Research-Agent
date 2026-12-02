from __future__ import annotations

import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

from backend.app.agents.state import ResearchState
from backend.app.core.logging_utils import make_trace_entry, reset_log_context, set_log_context

logger = logging.getLogger(__name__)

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_MD_MULTI_SRC_LINK_RE = re.compile(r"\[([^\]]+)\]\((SRC-\d{3}(?:\s*,\s*SRC-\d{3})+)\)", re.IGNORECASE)
_VERDICT_TAG_CHOICES = (
    r"PERMITTED|NOT PERMITTED|PERMITTED SUBJECT TO CONDITIONS|"
    r"APPLICABLE|NOT APPLICABLE|APPLICABLE SUBJECT TO CONDITIONS|"
    r"FURTHER VERIFICATION REQUIRED"
)
_VERDICT_TAG_STRIP_RE = re.compile(
    rf"^(\*\*(?:Yes|No|Conditional[^*]*|Further Verification Required)\*\*)\s*(?:\(\s*)?\[(?:{_VERDICT_TAG_CHOICES})\](?:\s*\))?[ \t]*",
    re.MULTILINE,
)
_VERDICT_LINE_RE = re.compile(
    r"^\*\*(Yes|No|Conditional[^*]*|Further Verification Required)\*\*[ \t]*$",
    re.MULTILINE,
)
_MD_HTTP_LINK_RE = re.compile(r"\[[^\]]+\]\(https?://[^)\s]+\)")
_SRC_REF_RE = re.compile(r"^(?:#|https?://)?(SRC-\d{3})$", re.IGNORECASE)
_LABEL_SRC_GROUP_RE = re.compile(
    r"\[([^\]\n]+?),\s*(SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\](?!\()",
    re.IGNORECASE,
)
_BARE_SRC_GROUP_RE = re.compile(r"(?<!\[)\[(SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\](?!\()", re.IGNORECASE)
_PAREN_SRC_GROUP_RE = re.compile(r"(?<!\])\((SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\)", re.IGNORECASE)
_NOTIF_CITE_RE = re.compile(r"Notification\s+No\.?\s*(\d+/\d{4})", re.IGNORECASE)
_CIRC_CITE_RE = re.compile(r"Circular\s+No\.?\s*(\d+/\d+/\d{4})", re.IGNORECASE)


def _compute_citation_coverage(report: str) -> tuple[int, int, float]:
    """Computes fraction of substantive advisory bullets containing a resolved URL citation."""
    total_claims = 0
    cited_claims = 0
    for raw_line in (report or "").splitlines():
        line = raw_line.strip()
        if not line or line == "---" or line.startswith("> "):
            continue
        if _VERDICT_LINE_RE.match(line):
            continue
        if re.match(r"^\*\*(?:Why(?:\s+Yes|\s+No[^*]*)?|Condition(?:s|\s*\([^)]*\))?|Key Statutory Exceptions)\*\*:?$", line, re.IGNORECASE):
            continue
        if line.startswith(("- ", "* ")) or re.match(r"^\d+\.\s+", line):
            total_claims += 1
            if _MD_HTTP_LINK_RE.search(line):
                cited_claims += 1
    if total_claims == 0:
        has_link = bool(_MD_HTTP_LINK_RE.search(report or ""))
        return (1 if has_link else 0), 0, (1.0 if has_link else 0.0)
    return cited_claims, total_claims, round(cited_claims / total_claims, 2)


async def validate_citations_node(state: ResearchState) -> dict[str, Any]:
    """Node 4: Deterministic post-generation audit resolving SRC-XXX links and checking citations against evidence."""
    t0 = time.perf_counter()
    tokens = set_log_context(
        conversation_id=state.conversation_id,
        research_id=state.research_id,
        node="validate_citations",
        tier=state.search_tier,
    )
    trace = list(state.execution_trace)

    try:
        if state.llm_unconfigured_guidance or state.needs_clarification or state.error_message:
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("validate_citations", state.search_tier, "skipped", dur))
            return {"current_step": "validate_citations", "execution_trace": trace}

        evidence_records = state.evidence_records or []
        report = state.final_report or ""

        if not evidence_records:
            dur = int((time.perf_counter() - t0) * 1000)
            trace.append(make_trace_entry("validate_citations", state.search_tier, "no_evidence", dur))
            return {
                "current_step": "validate_citations",
                "citation_validation": {
                    "verified_citations": [],
                    "unverified_claims": [],
                    "source_count": 0,
                    "tiers_used": state.attempted_tiers,
                    "links_resolved": 0,
                    "links_stripped": 0,
                    "validation_status": "No Evidence Retrieved",
                },
                "execution_trace": trace,
            }

        by_id: dict[str, dict[str, Any]] = {
            (e.get("source_id") or "").upper(): e for e in evidence_records if e.get("source_id")
        }
        evidence_urls: set[str] = {e.get("url", "") for e in evidence_records if e.get("url")}
        evidence_hosts: set[str] = {
            (urlparse(u).hostname or "").lower() for u in evidence_urls if urlparse(u).hostname
        }
        evidence_corpus = " ".join(
            f"{e.get('title', '')} {e.get('section_or_rule', '')} {e.get('excerpt', '')}"
            for e in evidence_records
        ) + f" {state.query}"

        unverified_claims: list[str] = []
        links_resolved = 0
        links_stripped = 0

        def _resolve_src_list(raw_group: str) -> str:
            nonlocal links_resolved, links_stripped
            parts: list[str] = []
            for token in raw_group.split(","):
                src_id = token.strip().upper()
                rec = by_id.get(src_id)
                if rec and rec.get("url"):
                    links_resolved += 1
                    parts.append(f"[{src_id}]({rec['url']})")
                else:
                    links_stripped += 1
                    unverified_claims.append(f"Unresolved source reference: {src_id}")
                    parts.append(f"{src_id} *(unverified)*")
            return ", ".join(parts)

        # Pass 0: Expand multi-source [Label](SRC-002, SRC-003) before single-target link audit
        audited_report = _MD_MULTI_SRC_LINK_RE.sub(
            lambda m: f"{m.group(1)} ({_resolve_src_list(m.group(2))})",
            report,
        )

        # Pass 1: Resolve [Label](SRC-XXX) and strip fabricated external URLs
        def _audit_md_link(match: re.Match[str]) -> str:
            nonlocal links_resolved, links_stripped
            label = match.group(1)
            target = match.group(2).strip()

            src_match = _SRC_REF_RE.match(target)
            if src_match:
                src_id = src_match.group(1).upper()
                rec = by_id.get(src_id)
                if rec and rec.get("url"):
                    links_resolved += 1
                    return f"[{label}]({rec['url']})"
                links_stripped += 1
                unverified_claims.append(f"Unresolved source reference: {target}")
                return f"{label} *(source reference unverified)*"

            if target in evidence_urls:
                return match.group(0)

            host = (urlparse(target).hostname or "").lower()
            if host and host in evidence_hosts:
                return match.group(0)

            links_stripped += 1
            unverified_claims.append(f"Removed ungrounded link URL: {target}")
            return f"{label} *(link unverified)*"

        audited_report = _MD_LINK_RE.sub(_audit_md_link, audited_report)
        audited_report = _VERDICT_TAG_STRIP_RE.sub(r"\1", audited_report)

        # Pass 1b: Convert [Section 17(5)(a), SRC-001] or [Label, SRC-001, SRC-002] into clickable links
        def _resolve_label_src_match(match: re.Match[str]) -> str:
            nonlocal links_resolved, links_stripped
            label = match.group(1).strip()
            raw_group = match.group(2).strip()
            if re.match(r"^SRC-\d{3}$", label, re.IGNORECASE):
                return _resolve_src_list(f"{label}, {raw_group}")
            tokens_list = [t.strip().upper() for t in raw_group.split(",") if t.strip()]
            if len(tokens_list) == 1:
                src_id = tokens_list[0]
                rec = by_id.get(src_id)
                if rec and rec.get("url"):
                    links_resolved += 1
                    return f"[{label}]({rec['url']})"
                links_stripped += 1
                unverified_claims.append(f"Unresolved source reference: {src_id}")
                return f"{label} *(source reference unverified)*"
            return f"{label} ({_resolve_src_list(raw_group)})"

        audited_report = _LABEL_SRC_GROUP_RE.sub(_resolve_label_src_match, audited_report)

        # Pass 2: Convert bare [SRC-008] / [SRC-003, SRC-007] into clickable links
        audited_report = _BARE_SRC_GROUP_RE.sub(
            lambda m: _resolve_src_list(m.group(1)),
            audited_report,
        )

        # Pass 3: Convert parenthetical (SRC-002) / (SRC-002, SRC-004) into clickable links
        audited_report = _PAREN_SRC_GROUP_RE.sub(
            lambda m: f"({_resolve_src_list(m.group(1))})",
            audited_report,
        )

        # Pass 4: Strip any bracket verdict tags leftover on the headline line
        audited_report = _VERDICT_TAG_STRIP_RE.sub(r"\1", audited_report)

        # Verdict-reasoning structural consistency check
        verdict_match = _VERDICT_LINE_RE.search(audited_report)
        if verdict_match:
            verdict_head = verdict_match.group(1).strip().lower()
            has_why_yes = bool(re.search(r"\*\*Why Yes\*\*", audited_report))
            has_why_no = bool(re.search(r"\*\*Why No\b", audited_report))
            if verdict_head == "no" and has_why_yes and not has_why_no:
                unverified_claims.append(
                    "Verdict-Reasoning Mismatch: Verdict says No but body contains only 'Why Yes' reasoning."
                )
            elif verdict_head == "yes" and has_why_no and not has_why_yes:
                unverified_claims.append(
                    "Verdict-Reasoning Mismatch: Verdict says Yes but body contains only 'Why No' reasoning."
                )

        # Dynamically check cited Notification & Circular numbers against retrieved evidence corpus
        for num in dict.fromkeys(_NOTIF_CITE_RE.findall(audited_report)):
            if num not in evidence_corpus:
                unverified_claims.append(f"Notification No. {num} cited without direct text match in retrieved sources")

        for num in dict.fromkeys(_CIRC_CITE_RE.findall(audited_report)):
            if num not in evidence_corpus:
                unverified_claims.append(f"Circular No. {num} cited without direct text match in retrieved sources")

        tiers_used = list(dict.fromkeys(
            e.get("source_tier", "official") for e in evidence_records
        ))
        has_unverified_fallback = "unverified_fallback" in tiers_used

        notices: list[str] = []
        if evidence_records and not any(e.get("fetch_status") == "fetched" for e in evidence_records):
            notices.append(
                "Note: Full statutory/portal pages could not be fetched (WAF/JS-SPA restrictions); this advisory relies on search snippets and should be verified directly via the linked URLs."
            )
        if has_unverified_fallback:
            notices.append(
                "Note: Primary official portals did not cover all points; fallback sources from the open web were consulted and should be cross-checked on CBIC/GST portals."
            )
        elif "official" not in tiers_used and "verified_secondary" in tiers_used:
            notices.append(
                "Note: Primary official portals did not return matching extracts for this query; verified secondary commentary was consulted and should be cross-checked against CBIC notifications/acts."
            )
        if unverified_claims:
            notices.append(
                f"Citation Audit: {len(unverified_claims)} citation(s) or external link(s) could not be matched directly in retrieved extracts and were stripped or flagged for verification."
            )

        if notices and audited_report:
            audited_report = audited_report.rstrip() + "\n\n---\n> " + "\n> ".join(notices)

        verified_citations = [
            {
                "source_id": e.get("source_id"),
                "title": e.get("title"),
                "url": e.get("url"),
                "authority": e.get("authority"),
                "source_tier": e.get("source_tier"),
                "fetch_status": e.get("fetch_status"),
                "section_or_rule": e.get("section_or_rule"),
                "verified": bool(e.get("verified")),
            }
            for e in evidence_records
        ]

        # Compute deduplicated + citation-grounded confidence score (0-100)
        seen_unique: set[str] = set()
        unique_official = 0
        unique_secondary = 0
        fully_fetched = 0
        has_dated_sources = False
        for e in evidence_records:
            dedup_key = e.get("canonical_key") or (
                e.get("sha256_hash")
                if e.get("sha256_hash") and not str(e.get("sha256_hash")).startswith("snippet-")
                else e.get("url") or e.get("source_id")
            )
            if e.get("fetch_status") == "fetched":
                fully_fetched += 1
            if (e.get("effective_date") and "not stated" not in str(e.get("effective_date")).lower()) or (
                e.get("document_date") and "not stated" not in str(e.get("document_date")).lower()
            ):
                has_dated_sources = True
            if dedup_key and dedup_key in seen_unique:
                continue
            if dedup_key:
                seen_unique.add(dedup_key)
            if e.get("source_tier") == "official":
                unique_official += 1
            elif e.get("source_tier") == "verified_secondary":
                unique_secondary += 1

        cited_claims, total_claims, citation_coverage = _compute_citation_coverage(audited_report)
        verify_status = (state.verification_result or {}).get("status", "")
        verify_repaired = bool((state.verification_result or {}).get("repaired"))
        verify_downgraded = bool((state.verification_result or {}).get("downgraded"))
        verify_penalty = (
            5 if verify_repaired and verify_status != "FAIL"
            else (35 if verify_status == "FAIL" else (8 if verify_status == "WARN" else 0))
        )

        retrieval_score = min(60, (unique_official * 22) + (unique_secondary * 10) + (min(fully_fetched, 4) * 5))
        citation_grounding_score = int(round(citation_coverage * 40)) if links_resolved > 0 else 0
        raw_score = (
            retrieval_score
            + citation_grounding_score
            - (len(unverified_claims) * 10)
            - (links_stripped * 5)
            - verify_penalty
        )
        confidence_score = max(0, min(100, raw_score))

        if links_resolved == 0 or (total_claims >= 2 and citation_coverage < 0.5):
            confidence_score = min(confidence_score, 65)
        if verify_status in ("SKIPPED_LOW_RISK", "SKIPPED", "ERROR", ""):
            confidence_score = min(confidence_score, 78)
        if fully_fetched == 0:
            confidence_score = min(confidence_score, 70)
        if verify_status == "FAIL":
            confidence_score = min(confidence_score, 45)

        score_components = {
            "unique_official_sources": unique_official,
            "unique_secondary_sources": unique_secondary,
            "fully_fetched": fully_fetched,
            "retrieval_score": retrieval_score,
            "citation_grounding_score": citation_grounding_score,
            "cited_claims": cited_claims,
            "total_claims": total_claims,
            "citation_coverage": citation_coverage,
            "unverified_claims": len(unverified_claims),
            "links_resolved": links_resolved,
            "links_stripped": links_stripped,
            "verification_status": verify_status or "NOT_RUN",
            "verification_repaired": verify_repaired,
            "verification_downgraded": verify_downgraded,
            "snippet_only_fallback": fully_fetched == 0,
            "has_dated_sources": has_dated_sources,
        }

        if verify_status == "FAIL":
            validation_status = "Verification Failed / Needs Review"
        elif verified_citations and not unverified_claims and links_resolved > 0:
            validation_status = "Passed"
        elif verified_citations:
            validation_status = "Passed with Warnings"
        else:
            validation_status = "Unverified / Baseline Analysis"

        validation_result = {
            "verified_citations": verified_citations,
            "unverified_claims": unverified_claims,
            "source_count": len(verified_citations),
            "tiers_used": tiers_used,
            "links_resolved": links_resolved,
            "links_stripped": links_stripped,
            "confidence_score": confidence_score,
            "score_components": score_components,
            "validation_status": validation_status,
        }

        dur = int((time.perf_counter() - t0) * 1000)
        trace.append(make_trace_entry(
            "validate_citations",
            state.search_tier,
            "ok",
            dur,
            {"resolved": links_resolved, "stripped": links_stripped, "unverified_claims": len(unverified_claims)},
        ))
        logger.info(f"Completed validate_citations in {dur}ms: {validation_result['validation_status']}")

        return {
            "current_step": "validate_citations",
            "final_report": audited_report,
            "citation_validation": validation_result,
            "execution_trace": trace,
        }
    finally:
        reset_log_context(tokens)
