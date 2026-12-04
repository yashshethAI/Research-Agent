from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class TurnoverComponent:
    """Single turnover line item for PAN-wide Section 2(6) aggregate turnover computation."""

    label: str
    state: str
    amount_rupees: float
    category: str = "taxable"  # taxable | exempt | export | inter_state | interest_exempt | inward_rcm | gst_tax


def compute_aggregate_turnover(
    components: list[TurnoverComponent],
    supplier_profile: str = "mixed",  # exclusive_goods | services | mixed
    special_category_state: bool = False,
    preceding_fy_turnover_rupees: float | None = None,
    supplies_via_eco_goods: bool = False,
) -> dict[str, Any]:
    """Deterministically aggregates PAN-wide turnover under Section 2(6) and tests registration thresholds."""
    if not components:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "aggregate_turnover",
            "missing_fields": ["turnover_components"],
        }

    included_items: list[dict[str, Any]] = []
    excluded_items: list[dict[str, Any]] = []
    interest_items: list[dict[str, Any]] = []
    states_present: list[str] = []

    core_total = 0.0
    interest_total = 0.0

    for comp in components:
        if comp.state and comp.state not in states_present:
            states_present.append(comp.state)
        cat = (comp.category or "taxable").strip().lower()
        row = asdict(comp)

        if cat in ("inward_rcm", "gst_tax"):
            excluded_items.append({**row, "reason": "Excluded by Section 2(6) CGST Act"})
        elif cat == "interest_exempt":
            interest_total += comp.amount_rupees
            interest_items.append({
                **row,
                "reason": "Exempt under Notification 12/2017-CT(R) Entry 27; included in Section 2(6) Aggregate Turnover (subject to Notification 10/2019 Explanation / Gujarat AAR nuance).",
            })
        else:
            core_total += comp.amount_rupees
            included_items.append(row)

    total_with_interest = core_total + interest_total
    prof = (supplier_profile or "mixed").strip().lower()
    if special_category_state:
        applicable_threshold = 1_000_000.0 if prof != "exclusive_goods" else 2_000_000.0
        threshold_basis = "Section 22(1) special category State threshold"
    elif prof == "exclusive_goods":
        applicable_threshold = 4_000_000.0
        threshold_basis = "Notification No. 10/2019-CT (₹40 lakh exclusive goods)"
    else:
        applicable_threshold = 2_000_000.0
        threshold_basis = "Section 22(1) CGST Act (₹20 lakh services / mixed goods & services)"

    exceeds_core = core_total > applicable_threshold
    exceeds_with_interest = total_with_interest > applicable_threshold

    notes: list[str] = []
    if len(states_present) > 1:
        notes.append(f"PAN-wide aggregation across {len(states_present)} States ({', '.join(states_present)}) per Section 2(6).")
    if supplies_via_eco_goods and preceding_fy_turnover_rupees is None:
        notes.append(
            "INSUFFICIENT_INPUT_NOTE: Notification 34/2023-CT ECO exemption requires verifying BOTH preceding-FY and current-FY aggregate turnover."
        )

    return {
        "status": "OK",
        "calculator": "aggregate_turnover",
        "statutory_basis": "Section 2(6) & Section 22(1) CGST Act, Notification 10/2019-CT, Notification 12/2017-CT(R) Entry 27",
        "inputs_used": {
            "components": [asdict(c) for c in components],
            "supplier_profile": prof,
            "special_category_state": special_category_state,
            "preceding_fy_turnover_rupees": preceding_fy_turnover_rupees,
        },
        "formula": "PAN-wide Sum(taxable + exempt + export + inter-State) across all States excluding inward RCM & GST taxes",
        "result": {
            "states_aggregated": states_present,
            "core_turnover_rupees": round(core_total, 2),
            "interest_receipts_rupees": round(interest_total, 2),
            "aggregate_turnover_with_interest_rupees": round(total_with_interest, 2),
            "core_turnover_lakh": round(core_total / 100_000.0, 2),
            "with_interest_lakh": round(total_with_interest / 100_000.0, 2),
            "applicable_threshold_rupees": applicable_threshold,
            "applicable_threshold_lakh": round(applicable_threshold / 100_000.0, 2),
            "threshold_basis": threshold_basis,
            "registration_required_on_core": exceeds_core,
            "registration_required_with_interest": exceeds_with_interest,
            "included_items": included_items,
            "interest_items": interest_items,
            "excluded_items": excluded_items,
            "notes": notes,
        },
    }
