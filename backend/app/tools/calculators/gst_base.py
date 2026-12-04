from __future__ import annotations

from typing import Any


def compute_gst_split(
    taxable_value: float,
    rate_percent: float,
    supply_type: str = "intra",
) -> dict[str, Any]:
    """Computes CGST/SGST or IGST tax amounts from an exclusive taxable value."""
    if taxable_value < 0 or rate_percent < 0:
        return {"status": "INSUFFICIENT_INPUTS", "reason": "Taxable value and GST rate must be non-negative."}

    total_tax = round(taxable_value * (rate_percent / 100.0), 2)
    stype = (supply_type or "intra").strip().lower()
    if stype == "inter":
        cgst = 0.0
        sgst = 0.0
        igst = total_tax
        split_rule = "Section 5 IGST Act (100% IGST)"
    else:
        cgst = round(total_tax / 2.0, 2)
        sgst = round(total_tax - cgst, 2)
        igst = 0.0
        split_rule = "Section 9 CGST + SGST Act (50% CGST + 50% SGST)"

    return {
        "status": "OK",
        "calculator": "gst_split",
        "statutory_basis": split_rule,
        "inputs_used": {"taxable_value": taxable_value, "rate_percent": rate_percent, "supply_type": stype},
        "formula": "Total Tax = Taxable Value * (Rate / 100)",
        "result": {
            "taxable_value": round(taxable_value, 2),
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "total_tax": total_tax,
            "invoice_total": round(taxable_value + total_tax, 2),
        },
    }


def extract_gst_inclusive(
    inclusive_amount: float,
    rate_percent: float,
    supply_type: str = "intra",
) -> dict[str, Any]:
    """Extracts taxable value and GST components from a GST-inclusive price under Rule 35 CGST Rules."""
    if inclusive_amount < 0 or rate_percent < 0:
        return {"status": "INSUFFICIENT_INPUTS", "reason": "Inclusive amount and GST rate must be non-negative."}

    taxable_value = round(inclusive_amount * 100.0 / (100.0 + rate_percent), 2)
    total_tax = round(inclusive_amount - taxable_value, 2)
    stype = (supply_type or "intra").strip().lower()
    if stype == "inter":
        cgst, sgst, igst = 0.0, 0.0, total_tax
    else:
        cgst = round(total_tax / 2.0, 2)
        sgst = round(total_tax - cgst, 2)
        igst = 0.0

    return {
        "status": "OK",
        "calculator": "rule_35_inclusive",
        "statutory_basis": "Rule 35 CGST Rules, 2017",
        "inputs_used": {"inclusive_amount": inclusive_amount, "rate_percent": rate_percent, "supply_type": stype},
        "formula": "Tax Amount = (Value inclusive of taxes * Tax Rate) / (100 + Sum of tax rates)",
        "result": {
            "inclusive_amount": round(inclusive_amount, 2),
            "taxable_value": taxable_value,
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "total_tax": total_tax,
        },
    }
