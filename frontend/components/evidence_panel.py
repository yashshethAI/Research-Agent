from __future__ import annotations

from typing import Any

import streamlit as st

_TIER_BADGES = {
    "official": ("Tier 1: Official", "#0d47a1"),
    "verified_secondary": ("Tier 2: Verified Secondary", "#2e7d32"),
    "unverified_fallback": ("Tier 3: Unverified Fallback", "#e65100"),
}


def render_evidence_panel(
    evidence_records: list[dict[str, Any]],
    confidence_score: int | None = None,
    verification_status: str | None = None,
) -> None:
    """Renders structured, clickable legal evidence retrieved across source tiers."""
    if not evidence_records:
        return

    badge_parts: list[str] = []
    if confidence_score is not None:
        badge_parts.append(f"Confidence: {confidence_score}/100")
    if verification_status and verification_status not in ("SKIPPED", "NOT_RUN"):
        badge_parts.append(f"Audit: {verification_status}")
    suffix = f" | {' · '.join(badge_parts)}" if badge_parts else ""

    with st.expander(f"📑 Retrieved Legal Evidence ({len(evidence_records)} Sources{suffix})", expanded=False):
        for e in evidence_records:
            src_id = e.get("source_id", "SRC")
            title = e.get("title", "Official Source")
            url = e.get("url", "#")
            authority = e.get("authority", "GST Authority")
            sec_rule = e.get("section_or_rule", "General Law")
            excerpt = e.get("excerpt", "")
            sha_hash = (e.get("sha256_hash") or "")[:12]
            tier = e.get("source_tier", "official")
            fetch_status = e.get("fetch_status", "fetched")
            tier_label, tier_color = _TIER_BADGES.get(tier, ("Source", "#455a64"))

            st.markdown(
                f"""
                <div style="border: 1px solid #e0e0e0; border-radius: 6px; padding: 12px; margin-bottom: 12px; background-color: #fdfdfd;">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                        <div>
                            <span style="background-color: #0d47a1; color: white; padding: 2px 8px; border-radius: 4px; font-size: 0.8em; font-weight: bold;">
                                {src_id}
                            </span>
                            <span style="background-color: {tier_color}; color: white; padding: 2px 8px; border-radius: 4px; font-size: 0.78em; margin-left: 6px;">
                                {tier_label} ({fetch_status})
                            </span>
                        </div>
                        <span style="font-size: 0.8em; color: #666;">
                            <b>SHA-256:</b> <code>{sha_hash}</code>
                        </span>
                    </div>
                    <div style="font-size: 1.05em; font-weight: 600; margin-bottom: 4px;">
                        <a href="{url}" target="_blank" style="text-decoration: none; color: #1565c0;">
                            🔗 {title}
                        </a>
                    </div>
                    <div style="font-size: 0.85em; color: #444; margin-bottom: 8px;">
                        <b>Authority:</b> {authority} &nbsp;|&nbsp; <b>Provisions:</b> <code>{sec_rule}</code>
                    </div>
                    <div style="font-size: 0.9em; background-color: #f5f5f5; padding: 8px; border-radius: 4px; border-left: 3px solid #1976d2; font-family: monospace;">
                        {excerpt}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
