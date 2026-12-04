from __future__ import annotations

from typing import Any


def compute_rule89_4_refund(
    net_itc_rupees: float | None = None,
    turnover_zero_rated_rupees: float | None = None,
    adjusted_total_turnover_rupees: float | None = None,
) -> dict[str, Any]:
    """Computes zero-rated LUT refund under Rule 89(4), returning INSUFFICIENT_INPUTS if period data is absent."""
    missing: list[str] = []
    if net_itc_rupees is None:
        missing.append("net_itc_rupees")
    if turnover_zero_rated_rupees is None:
        missing.append("turnover_zero_rated_rupees")
    if adjusted_total_turnover_rupees is None:
        missing.append("adjusted_total_turnover_rupees")

    if missing:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "rule_89_4_refund",
            "statutory_basis": "Rule 89(4) CGST Rules, 2017 r/w Section 54(3) CGST Act",
            "formula": "Refund Amount = (Turnover of zero-rated supply of goods + services) * Net ITC / Adjusted Total Turnover",
            "missing_fields": missing,
            "reason": "Relevant tax-period Net ITC, zero-rated turnover, and Adjusted Total Turnover are required before calculating a numeric refund.",
        }

    assert net_itc_rupees is not None
    assert turnover_zero_rated_rupees is not None
    assert adjusted_total_turnover_rupees is not None

    if adjusted_total_turnover_rupees <= 0 or net_itc_rupees < 0 or turnover_zero_rated_rupees < 0:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "rule_89_4_refund",
            "missing_fields": ["valid_positive_adjusted_total_turnover"],
        }

    refund_amount = round((turnover_zero_rated_rupees * net_itc_rupees) / adjusted_total_turnover_rupees, 2)
    return {
        "status": "OK",
        "calculator": "rule_89_4_refund",
        "statutory_basis": "Rule 89(4) CGST Rules, 2017 r/w Section 54(3) CGST Act",
        "inputs_used": {
            "net_itc_rupees": net_itc_rupees,
            "turnover_zero_rated_rupees": turnover_zero_rated_rupees,
            "adjusted_total_turnover_rupees": adjusted_total_turnover_rupees,
        },
        "formula": "Refund Amount = (Turnover of zero-rated supply of goods + services) * Net ITC / Adjusted Total Turnover",
        "result": {"max_refund_rupees": min(refund_amount, net_itc_rupees), "formula_value_rupees": refund_amount},
    }
