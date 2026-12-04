from __future__ import annotations

import re
from typing import Any

from backend.app.knowledge.store import normalize_transaction_date
from backend.app.tools.calculators.e_invoice import evaluate_einvoice_applicability
from backend.app.tools.calculators.gst_base import extract_gst_inclusive
from backend.app.tools.calculators.itc import compute_rule37_reversal
from backend.app.tools.calculators.refund import compute_rule89_4_refund
from backend.app.tools.calculators.time_of_supply import evaluate_time_of_supply
from backend.app.tools.calculators.turnover import TurnoverComponent, compute_aggregate_turnover

_CURRENCY_NUM_PAT = r"(?:₹\s*|\brs\.?(?=\s*\d)\s*)(\d[\d,]*(?:\.\d+)?)"


def _parse_indian_number(num_str: str, unit_str: str | None) -> float | None:
    cleaned = (num_str or "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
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
        amt_m = re.search(rf"{_CURRENCY_NUM_PAT}\s*(lakh|lac|crore|cr)?", q, re.IGNORECASE)
        rate_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:gst)?", q, re.IGNORECASE)
        if amt_m and rate_m:
            parsed_inc = _parse_indian_number(amt_m.group(1), amt_m.group(2))
            if parsed_inc is not None:
                supply_type = "inter" if "inter-state" in q_l or "igst" in q_l else "intra"
                outputs.append(
                    extract_gst_inclusive(
                        inclusive_amount=parsed_inc,
                        rate_percent=float(rate_m.group(1)),
                        supply_type=supply_type,
                    )
                )

    # 2. Aggregate turnover & registration threshold (Category 1)
    is_wholly_exempt_sec23 = bool(
        re.search(r"\b(?:wholly[\s-]+exempt|exclusively[\s-]+in[\s-]+(?:wholly[\s-]+)?exempt)\b", q_l)
    )
    if (
        not is_wholly_exempt_sec23
        and any(k in q_l for k in ("aggregate turnover", "turnover", "register", "registration", "threshold"))
    ):
        comp_matches = re.finditer(
            rf"{_CURRENCY_NUM_PAT}\s*(lakh|lac|crore|cr)?",
            q,
            re.IGNORECASE,
        )
        components: list[TurnoverComponent] = []
        state_names = ("gujarat", "maharashtra", "karnataka", "delhi", "tamil nadu", "uttar pradesh", "rajasthan")
        all_matches = list(comp_matches)
        for idx, m in enumerate(all_matches):
            amt = _parse_indian_number(m.group(1), m.group(2))
            if amt is None:
                continue
            prev_end = all_matches[idx - 1].end() if idx > 0 else max(0, m.start() - 55)
            next_start = all_matches[idx + 1].start() if idx + 1 < len(all_matches) else min(len(q), m.end() + 55)
            pre_ctx = q[prev_end : m.start()].lower()
            post_ctx = q[m.end() : next_start].lower()
            immediate_pre = q[max(0, m.start() - 32) : m.start()].lower()
            wide_ctx = q[max(0, m.start() - 45) : min(len(q), m.end() + 45)].lower()
            local_pre = re.split(r"[,;.(]|\band\b|\bplus\b", pre_ctx)[-1]
            local_post = re.split(r"[,;.)]|\band\b|\bplus\b", post_ctx)[0]
            ctx = f"{local_pre} {local_post}"

            if re.search(r"\b(?:total|aggregate|threshold|limit|exceeds?|above|below)\s*[:—-]?\s*$", immediate_pre):
                continue
            if re.search(r"\bor\s+$", immediate_pre) and amt in (1_000_000.0, 2_000_000.0, 4_000_000.0):
                continue
            if amt in (1_000_000.0, 2_000_000.0, 4_000_000.0) and any(
                k in wide_ctx for k in ("threshold", "limit", "applies", "above", "exceed")
            ):
                continue

            # Prefer state explicitly named inside the same clause
            detected_state = next((s.title() for s in state_names if s in ctx), "Primary State")

            if any(k in ctx for k in ("gst collected", "gst tax", "tax collected", "cgst", "sgst", "igst")):
                cat = "gst_tax"
            elif "rcm" in ctx or "reverse charge" in ctx:
                cat = "inward_rcm"
            elif "interest" in ctx:
                cat = "interest_exempt"
            elif "exempt" in ctx and "taxable" not in ctx:
                cat = "exempt"
            elif "export" in ctx:
                cat = "export"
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
            rf"{_CURRENCY_NUM_PAT}\s*(crore|cr)\s*(?:in|for)?\s*(?:FY\s*)?(20\d{{2}}[-/–]\d{{2,4}})",
            q,
            re.IGNORECASE,
        )
        if fy_pairs:
            by_fy = {f"FY {fy}": float(amt.replace(",", "")) for amt, _, fy in fy_pairs}
            outputs.append(evaluate_einvoice_applicability(by_fy))

    # 4. 180-day Rule 37 ITC reversal
    if ("180 day" in q_l or "rule 37" in q_l) and ("unpaid" in q_l or "reversal" in q_l):
        inv_m = re.search(rf"invoice\s+(?:value\s+|of\s+)?{_CURRENCY_NUM_PAT}", q, re.IGNORECASE)
        itc_m = re.search(rf"(?:itc|credit)\s+(?:of\s+)?{_CURRENCY_NUM_PAT}", q, re.IGNORECASE)
        unpaid_m = re.search(rf"(?:unpaid|leaves|balance)\s+(?:of\s+)?{_CURRENCY_NUM_PAT}", q, re.IGNORECASE)
        if inv_m and itc_m and unpaid_m:
            inv_v = _parse_indian_number(inv_m.group(1), None)
            itc_v = _parse_indian_number(itc_m.group(1), None)
            unpaid_v = _parse_indian_number(unpaid_m.group(1), None)
            if inv_v is not None and itc_v is not None and unpaid_v is not None:
                outputs.append(
                    compute_rule37_reversal(
                        invoice_total_rupees=inv_v,
                        itc_claimed_rupees=itc_v,
                        unpaid_amount_rupees=unpaid_v,
                    )
                )

    # 5. Rule 89(4) refund check (ensure missing-input abstention is surfaced explicitly)
    if "rule 89(4)" in q_l or ("refund" in q_l and "lut" in q_l):
        if "net itc" not in q_l or "adjusted total turnover" not in q_l:
            outputs.append(compute_rule89_4_refund())

    # 6. Category 2: Time of Supply date resolution
    if any(k in q_l for k in ("time of supply", "invoice due date", "removes goods", "completed on", "receipt voucher")):
        date_pat = r"(\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?),?\s+20\d{2})"
        month_alias = {"jan": "January", "feb": "February", "mar": "March", "apr": "April", "jun": "June", "jul": "July", "aug": "August", "sep": "September", "sept": "September", "oct": "October", "nov": "November", "dec": "December"}

        def _norm_d(pattern: str) -> str | None:
            m_d = re.search(pattern, q, re.IGNORECASE)
            if not m_d:
                return None
            raw_d = m_d.group(1)
            for abbr, full in month_alias.items():
                raw_d = re.sub(rf"\b{abbr}\b", full, raw_d, flags=re.IGNORECASE)
            return normalize_transaction_date(raw_d)

        is_service = any(k in q_l for k in ("service", "consultancy", "advocate"))
        is_rcm = "rcm" in q_l or "reverse charge" in q_l
        ev_d = _norm_d(rf"(?:remov(?:es|ed)|complet(?:ed|ion))\s+(?:goods\s+)?(?:from\s+\w+(?:\s+\w+)?\s+)?on\s+{date_pat}")
        inv_d = _norm_d(rf"invoice\s+(?:was\s+)?issued\s+(?:on\s+)?{date_pat}")
        adv_d = _norm_d(rf"advance[^.\n]*?\bon\s+{date_pat}")
        bal_d = _norm_d(rf"(?:balance|payment)[^.\n]*?\b(?:received|paid)\s+(?:on\s+)?{date_pat}")

        if ev_d or inv_d or adv_d or bal_d:
            outputs.append(
                evaluate_time_of_supply(
                    supply_type="services" if is_service else "goods",
                    event_date=ev_d,
                    invoice_date=inv_d,
                    advance_payment_date=adv_d,
                    balance_payment_date=bal_d,
                    is_composition=("composition" in q_l),
                    reverse_charge=is_rcm,
                )
            )

    return outputs
