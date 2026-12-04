from __future__ import annotations

from backend.app.tools.calculators import (
    TurnoverComponent,
    compute_aggregate_turnover,
    compute_gst_split,
    compute_rule37_reversal,
    compute_rule89_4_refund,
    evaluate_einvoice_applicability,
    extract_gst_inclusive,
    run_deterministic_calculators,
)


def test_aggregate_turnover_sums_multiple_states_and_exclusions():
    # Matches Q19: Gujarat 28L + Gujarat exempt 18L + Maharashtra 10L + Bank interest 2L
    comps = [
        TurnoverComponent("Gujarat taxable", "Gujarat", 2_800_000.0, "taxable"),
        TurnoverComponent("Gujarat exempt", "Gujarat", 1_800_000.0, "exempt"),
        TurnoverComponent("Maharashtra taxable", "Maharashtra", 1_000_000.0, "taxable"),
        TurnoverComponent("Bank interest", "Gujarat", 200_000.0, "interest_exempt"),
        TurnoverComponent("Inward RCM GTA", "Gujarat", 500_000.0, "inward_rcm"),
    ]
    out = compute_aggregate_turnover(comps, supplier_profile="mixed")
    res = out["result"]
    assert res["core_turnover_lakh"] == 56.0
    assert res["with_interest_lakh"] == 58.0
    assert res["applicable_threshold_lakh"] == 20.0
    assert res["registration_required_on_core"] is True
    assert "Maharashtra" in res["states_aggregated"]


def test_rule_35_inclusive_and_gst_split():
    inc = extract_gst_inclusive(118_000.0, 18.0, supply_type="intra")
    assert inc["result"]["taxable_value"] == 100_000.0
    assert inc["result"]["cgst"] == 9_000.0
    assert inc["result"]["sgst"] == 9_000.0

    split = compute_gst_split(200_000.0, 18.0, supply_type="inter")
    assert split["result"]["igst"] == 36_000.0
    assert split["result"]["invoice_total"] == 236_000.0


def test_rule_37_reversal_and_einvoice_lookback_and_rule89_abstention():
    rev = compute_rule37_reversal(invoice_total_rupees=1_180_000.0, itc_claimed_rupees=180_000.0, unpaid_amount_rupees=472_000.0)
    assert rev["result"]["unpaid_percent"] == 40.0
    assert rev["result"]["reversal_itc_rupees"] == 72_000.0
    assert rev["result"]["interest_applicable"] is True

    einv = evaluate_einvoice_applicability({"FY 2025-26": 4.0, "FY 2022-23": 8.0})
    assert einv["result"]["peak_preceding_fy"] == "FY 2022-23"
    assert einv["result"]["b2b_export_irn_mandatory"] is True
    assert einv["result"]["b2c_irn_mandatory"] is False

    ref_missing = compute_rule89_4_refund()
    assert ref_missing["status"] == "INSUFFICIENT_INPUTS"
    assert "net_itc_rupees" in ref_missing["missing_fields"]


def test_dispatcher_detects_q19_and_q7_from_natural_language():
    q19 = (
        "In December 2026, a supplier in Gujarat has ₹28 lakh taxable supplies and ₹18 lakh exempt supplies in Gujarat, "
        "plus ₹10 lakh taxable supplies from a Maharashtra branch under the same PAN, and ₹2 lakh savings bank interest. "
        "Must they register for GST?"
    )
    calcs_q19 = run_deterministic_calculators(q19)
    assert calcs_q19
    assert calcs_q19[0]["result"]["core_turnover_lakh"] == 56.0
    assert calcs_q19[0]["result"]["with_interest_lakh"] == 58.0

    q7 = "A company had aggregate turnover of ₹4 crore in FY 2025-26, but ₹8 crore in FY 2022-23. Does e-invoicing apply?"
    calcs_q7 = run_deterministic_calculators(q7)
    assert calcs_q7
    assert calcs_q7[0]["result"]["b2b_export_irn_mandatory"] is True
    assert calcs_q7[0]["result"]["b2c_irn_mandatory"] is False
