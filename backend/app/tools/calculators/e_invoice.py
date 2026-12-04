from __future__ import annotations

import re
from typing import Any


def _extract_fy_start_year(fy_label: str) -> int | None:
    m = re.search(r"(20\d{2})", fy_label or "")
    return int(m.group(1)) if m else None


def evaluate_einvoice_applicability(
    turnovers_by_fy_crore: dict[str, float],
    threshold_crore: float = 5.0,
) -> dict[str, Any]:
    """Evaluates Rule 48(4) / Notification 13/2020-CT (amended to ₹5 Cr) across ANY preceding FY from 2017-18 onward."""
    if not turnovers_by_fy_crore:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "e_invoice_lookback",
            "missing_fields": ["turnovers_by_fy_crore"],
        }

    eligible_preceding: dict[str, float] = {}
    for fy, val in turnovers_by_fy_crore.items():
        start_y = _extract_fy_start_year(fy)
        if start_y is not None and start_y >= 2017:
            eligible_preceding[fy] = float(val)

    if not eligible_preceding:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "e_invoice_lookback",
            "missing_fields": ["preceding_fy_from_2017_18"],
        }

    peak_fy, peak_val = max(eligible_preceding.items(), key=lambda item: item[1])
    applies_b2b = peak_val > threshold_crore

    return {
        "status": "OK",
        "calculator": "e_invoice_lookback",
        "statutory_basis": "Rule 48(4) CGST Rules r/w Notification No. 13/2020-CT (amended by 10/2023-CT w.e.f. 01-08-2023)",
        "inputs_used": {"turnovers_by_fy_crore": eligible_preceding, "threshold_crore": threshold_crore},
        "formula": "Applies to B2B/exports if Aggregate Turnover > ₹5 Cr in ANY preceding FY from FY 2017-18 onward; B2C IRN excluded.",
        "result": {
            "peak_preceding_fy": peak_fy,
            "peak_preceding_turnover_crore": peak_val,
            "threshold_crore": threshold_crore,
            "b2b_export_irn_mandatory": applies_b2b,
            "b2c_irn_mandatory": False,
        },
    }
