from __future__ import annotations

from typing import Any


def compute_rule37_reversal(
    invoice_total_rupees: float,
    itc_claimed_rupees: float,
    unpaid_amount_rupees: float,
    interest_rate_percent_pa: float | None = None,
    delay_days: int | None = None,
) -> dict[str, Any]:
    """Computes proportionate ITC reversal under Rule 37(1) / Second Proviso to Section 16(2) CGST Act."""
    if invoice_total_rupees <= 0 or itc_claimed_rupees < 0 or unpaid_amount_rupees < 0:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "rule_37_reversal",
            "reason": "Positive invoice total and non-negative ITC/unpaid amounts required.",
        }
    if unpaid_amount_rupees > invoice_total_rupees:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "rule_37_reversal",
            "reason": "Unpaid amount cannot exceed total invoice value.",
        }

    unpaid_ratio = unpaid_amount_rupees / invoice_total_rupees
    reversal_itc = round(itc_claimed_rupees * unpaid_ratio, 2)

    interest_amount: float | None = None
    interest_status = "REQUIRES_DATES_AND_RATE_FOR_EXACT_RUPEE_INTEREST"
    if interest_rate_percent_pa is not None and delay_days is not None and delay_days >= 0:
        interest_amount = round(reversal_itc * (interest_rate_percent_pa / 100.0) * (delay_days / 365.0), 2)
        interest_status = "COMPUTED"

    return {
        "status": "OK",
        "calculator": "rule_37_reversal",
        "statutory_basis": "Second Proviso to Section 16(2) CGST Act r/w Rule 37(1) & Section 50 CGST Act",
        "inputs_used": {
            "invoice_total_rupees": invoice_total_rupees,
            "itc_claimed_rupees": itc_claimed_rupees,
            "unpaid_amount_rupees": unpaid_amount_rupees,
            "interest_rate_percent_pa": interest_rate_percent_pa,
            "delay_days": delay_days,
        },
        "formula": "Reversal ITC = ITC Claimed * (Unpaid Consideration / Total Invoice Value); interest payable u/s 50",
        "result": {
            "unpaid_ratio": round(unpaid_ratio, 6),
            "unpaid_percent": round(unpaid_ratio * 100.0, 2),
            "reversal_itc_rupees": reversal_itc,
            "interest_applicable": unpaid_amount_rupees > 0,
            "interest_status": interest_status,
            "interest_rupees": interest_amount,
        },
    }
