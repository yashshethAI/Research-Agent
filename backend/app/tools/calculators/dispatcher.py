from __future__ import annotations

import re
from typing import Any

from backend.app.tools.calculators.e_invoice import evaluate_einvoice_applicability
from backend.app.tools.calculators.gst_base import extract_gst_inclusive
from backend.app.tools.calculators.itc import compute_rule37_reversal
from backend.app.tools.calculators.refund import compute_rule89_4_refund
from backend.app.tools.calculators.turnover import TurnoverComponent, compute_aggregate_turnover


def _parse_indian_number(num_str: str, unit_str: str | None) -> float:
    val = float(num_str.replace(",", "").strip())
    u = (unit_str or "").strip().lower()
    if u.startswith("lakh") or u == "lac" or u == "l":
        return val * 100_000.0
    if u.startswith("crore") or u == "cr":
        return val * 10_000_000.0
    return val


def run_deterministic_calculators(query: str, extracted_facts: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Extracts explicit calculation problems from query/facts and runs deterministic verified GST formulas."""
    q = (query or "").strip()
    q_l = q.lower()
    outputs: list[dict[str, Any]] = []

    # 1. Rule 35 GST-inclusive extraction
    if "inclusive" in q_l:
        amt_m = re.search(r"(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)\s*(lakh|lac|crore|cr)?", q, re.IGNORECASE)
        rate_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:gst)?", q, re.IGNORECASE)
        if amt_m and rate_m:
            supply_type = "inter" if "inter-state" in q_l or "igst" in q_l else "intra"
            outputs.append(
                extract_gst_inclusive(
                    inclusive_amount=_parse_indian_number(amt_m.group(1), amt_m.group(2)),
                    rate_percent=float(rate_m.group(1)),
                    supply_type=supply_type,
                )
            )

    # 2. Aggregate turnover & registration threshold (Category 1)
    if any(k in q_l for k in ("aggregate turnover", "turnover", "register", "registration", "threshold")):
        comp_matches = re.finditer(
            r"(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)\s*(lakh|lac|crore|cr)?",
            q,
            re.IGNORECASE,
        )
        components: list[TurnoverComponent] = []
        state_names = ("gujarat", "maharashtra", "karnataka", "delhi", "tamil nadu", "uttar pradesh", "rajasthan")
        all_matches = list(comp_matches)
        for idx, m in enumerate(all_matches):
            amt = _parse_indian_number(m.group(1), m.group(2))
            prev_end = all_matches[idx - 1].end() if idx > 0 else max(0, m.start() - 55)
            next_start = all_matches[idx + 1].start() if idx + 1 < len(all_matches) else min(len(q), m.end() + 55)
            pre_ctx = q[prev_end : m.start()].lower()
            post_ctx = q[m.end() : next_start].lower()
            local_pre = re.split(r"[,;.]|\band\b|\bplus\b", pre_ctx)[-1]
            local_post = re.split(r"[,;.]|\band\b|\bplus\b", post_ctx)[0]
            ctx = f"{local_pre} {local_post}"

            if amt in (1_000_000.0, 2_000_000.0, 4_000_000.0) and ("threshold" in ctx or "limit" in ctx):
                continue

            # Prefer state explicitly named inside the same clause
            detected_state = next((s.title() for s in state_names if s in ctx), "Primary State")

            if "interest" in ctx:
                cat = "interest_exempt"
            elif "exempt" in ctx and "taxable" not in ctx:
                cat = "exempt"
            elif "export" in ctx:
                cat = "export"
            elif "rcm" in ctx:
                cat = "inward_rcm"
            else:
                cat = "taxable"

            label_slice = q[max(prev_end, m.start() - 25) : min(next_start, m.end() + 35)].strip(" ,.;:")
            components.append(TurnoverComponent(label=label_slice, state=detected_state, amount_rupees=amt, category=cat))

        if len(components) >= 2 and "e-invoic" not in q_l:
            has_service_cue = any(k in q_l for k in ("service", "mixed", "interest")) and "exclusively in goods" not in q_l
            profile = "mixed" if has_service_cue else "exclusive_goods"
            outputs.append(
                compute_aggregate_turnover(
                    components=components,
                    supplier_profile=profile,
                    supplies_via_eco_goods=("eco" in q_l or "e-commerce" in q_l),
                )
            )

    # 3. E-invoice lookback across FYs from 2017-18 onward
    if "e-invoic" in q_l or "einvoic" in q_l or "irn" in q_l:
        fy_pairs = re.findall(
            r"(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)\s*(crore|cr)\s*(?:in|for)?\s*(?:FY\s*)?(20\d{2}[-/–]\d{2,4})",
            q,
            re.IGNORECASE,
        )
        if fy_pairs:
            by_fy = {f"FY {fy}": float(amt) for amt, _, fy in fy_pairs}
            outputs.append(evaluate_einvoice_applicability(by_fy))

    # 4. 180-day Rule 37 ITC reversal
    if ("180 day" in q_l or "rule 37" in q_l) and ("unpaid" in q_l or "reversal" in q_l):
        inv_m = re.search(r"invoice\s+(?:value\s+|of\s+)?(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)", q, re.IGNORECASE)
        itc_m = re.search(r"(?:itc|credit)\s+(?:of\s+)?(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)", q, re.IGNORECASE)
        unpaid_m = re.search(r"(?:unpaid|leaves|balance)\s+(?:of\s+)?(?:₹|rs\.?\s*)([\d,]+(?:\.\d+)?)", q, re.IGNORECASE)
        if inv_m and itc_m and unpaid_m:
            outputs.append(
                compute_rule37_reversal(
                    invoice_total_rupees=_parse_indian_number(inv_m.group(1), None),
                    itc_claimed_rupees=_parse_indian_number(itc_m.group(1), None),
                    unpaid_amount_rupees=_parse_indian_number(unpaid_m.group(1), None),
                )
            )

    # 5. Rule 89(4) refund check (ensure missing-input abstention is surfaced explicitly)
    if "rule 89(4)" in q_l or ("refund" in q_l and "lut" in q_l):
        if "net itc" not in q_l or "adjusted total turnover" not in q_l:
            outputs.append(compute_rule89_4_refund())

    return outputs
