from __future__ import annotations

import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

from backend.app.agents.state import ResearchState
from backend.app.core.logging_utils import make_trace_entry, reset_log_context, set_log_context
from backend.app.tools.provision_audit import anchor_matches_record, find_unretrieved_provisions

logger = logging.getLogger(__name__)

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_MD_MULTI_SRC_LINK_RE = re.compile(r"\[([^\]]+)\]\((SRC-\d{3}(?:\s*,\s*SRC-\d{3})+)\)", re.IGNORECASE)
_SRC_REF_RE = re.compile(r"^(?:#|https?://)?(SRC-\d{3})$", re.IGNORECASE)
_LABEL_SRC_GROUP_RE = re.compile(
    r"\[([^\]\n]+?),\s*(SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\](?!\()",
    re.IGNORECASE,
)
_BARE_SRC_GROUP_RE = re.compile(r"(?<!\[)\[(SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\](?!\()", re.IGNORECASE)
_PAREN_SRC_GROUP_RE = re.compile(r"(?<!\])\((SRC-\d{3}(?:\s*,\s*SRC-\d{3})*)\)", re.IGNORECASE)
_UNBRACKETED_SRC_RE = re.compile(r"\*{0,2}\b(SRC-\d{3})\b\*{0,2}", re.IGNORECASE)
_VERIFY_ALERT_SPLIT_RE = re.compile(
    r"^(.*?)(\n\n---\n>\s*\*\*Verification Audit Alert\*\*.*)$",
    re.DOTALL,
)
_LEAKED_INTERNAL_LINE_RE = re.compile(
    r"(?im)^[ \t>*-]*(?:#{1,4}\s*)?(?:Retrieved\s+Legal\s+Evidence\s*\(\d+\s*Sources?\)|"
    r"Retrieved\s+Evidence:|Facts\s*&\s*Assumptions:|"
    r"Allowed\s+Provisions\s+in\s+Retrieved\s+Evidence[^:\n]*:)\s*$"
)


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
        if state.llm_unconfigured_guidance or state.error_message:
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

        def _find_matching_record(label: str, preferred_rec: dict[str, Any] | None) -> tuple[dict[str, Any] | None, bool]:
            if preferred_rec and preferred_rec.get("url") and anchor_matches_record(label, preferred_rec):
                return preferred_rec, True
            for candidate in evidence_records:
                if candidate.get("url") and anchor_matches_record(label, candidate):
                    return candidate, True
            return preferred_rec, False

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
                matched_rec, aligned = _find_matching_record(label, rec)
                if matched_rec and matched_rec.get("url") and aligned:
                    links_resolved += 1
                    return f"[{label}]({matched_rec['url']})"
                links_stripped += 1
                if rec and rec.get("url") and not aligned:
                    unverified_claims.append(f"Anchor-source mismatch for '{label}' linked to {src_id}")
                    return f"{label} *(source mismatch — unverified)*"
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
                matched_rec, aligned = _find_matching_record(label, rec)
                if matched_rec and matched_rec.get("url") and aligned:
                    links_resolved += 1
                    return f"[{label}]({matched_rec['url']})"
                links_stripped += 1
                if rec and rec.get("url") and not aligned:
                    unverified_claims.append(f"Anchor-source mismatch for '{label}' linked to {src_id}")
                    return f"{label} *(source mismatch — unverified)*"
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

        # Pass 3b: Convert bare or bold unbracketed **SRC-004** / SRC-004 outside existing Markdown links
        def _replace_outside_md_links(text: str) -> str:
            out_parts: list[str] = []
            cursor = 0
            for link_m in _MD_LINK_RE.finditer(text):
                segment = text[cursor : link_m.start()]
                out_parts.append(_UNBRACKETED_SRC_RE.sub(lambda m: _resolve_src_list(m.group(1)), segment))
                out_parts.append(link_m.group(0))
                cursor = link_m.end()
            out_parts.append(_UNBRACKETED_SRC_RE.sub(lambda m: _resolve_src_list(m.group(1)), text[cursor:]))
            return "".join(out_parts)

        audited_report = _replace_outside_md_links(audited_report)

        # Separate any Verification Audit Alert banner appended by verify_answer before Pass 5
        verify_banner = ""
        banner_match = _VERIFY_ALERT_SPLIT_RE.match(audited_report)
        if banner_match:
            audited_report = banner_match.group(1)
            verify_banner = banner_match.group(2)

        # Pass 4: Strip any leaked internal prompt or UI drawer headings
        audited_report = _LEAKED_INTERNAL_LINE_RE.sub("", audited_report)
        audited_report = re.sub(r"\n{3,}", "\n\n", audited_report).strip()

        # Pass 5: Strict final gate auditing ALL cited Sections, Rules, Notifications & Circulars against evidence_records only
        extra_unretrieved_for_banner = 0
        for item in find_unretrieved_provisions(audited_report, evidence_records):
            claim_msg = f"{item['display']} cited without direct text match in retrieved sources"
            if claim_msg not in unverified_claims:
                unverified_claims.append(claim_msg)
            if not verify_banner or item["display"].lower() not in verify_banner.lower():
                extra_unretrieved_for_banner += 1

        if verify_banner:
            audited_report = (audited_report.rstrip() + verify_banner) if audited_report else verify_banner.lstrip()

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
        needs_citation_notice = bool(unverified_claims) and (
            not verify_banner or links_stripped > 0 or extra_unretrieved_for_banner > 0
        )
        if needs_citation_notice:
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

        # Compute deduplicated confidence score (0-100)
        seen_unique: set[str] = set()
        unique_official = 0
        unique_secondary = 0
        fully_fetched = 0
        for e in evidence_records:
            dedup_key = e.get("canonical_key") or (
                e.get("sha256_hash")
                if e.get("sha256_hash") and not str(e.get("sha256_hash")).startswith("snippet-")
                else e.get("url") or e.get("source_id")
            )
            if e.get("fetch_status") == "fetched":
                fully_fetched += 1
            if dedup_key and dedup_key in seen_unique:
                continue
            if dedup_key:
                seen_unique.add(dedup_key)
            if e.get("source_tier") == "official":
                unique_official += 1
            elif e.get("source_tier") == "verified_secondary":
                unique_secondary += 1

        verify_status = (state.verification_result or {}).get("status", "")
        verify_repaired = bool((state.verification_result or {}).get("repaired"))
        verify_penalty = (
            5 if (verify_status == "FAIL" and verify_repaired)
            else (20 if verify_status == "FAIL" else (5 if verify_status == "WARN" else 0))
        )
        score_components = {
            "unique_official_sources": unique_official,
            "unique_secondary_sources": unique_secondary,
            "fully_fetched": fully_fetched,
            "unverified_claims": len(unverified_claims),
            "links_stripped": links_stripped,
            "verification_status": verify_status or "NOT_RUN",
        }
        raw_score = (
            min(100, (unique_official * 30) + (unique_secondary * 15) + (min(fully_fetched, 4) * 8))
            - (len(unverified_claims) * 10)
            - (links_stripped * 5)
            - verify_penalty
        )
        confidence_score = max(0, min(100, raw_score))

        validation_result = {
            "verified_citations": verified_citations,
            "unverified_claims": unverified_claims,
            "source_count": len(verified_citations),
            "tiers_used": tiers_used,
            "links_resolved": links_resolved,
            "links_stripped": links_stripped,
            "confidence_score": confidence_score,
            "score_components": score_components,
            "validation_status": (
                "Passed" if verified_citations and not unverified_claims and verify_status != "FAIL"
                else ("Passed with Warnings" if verified_citations else "Unverified / Baseline Analysis")
            ),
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
