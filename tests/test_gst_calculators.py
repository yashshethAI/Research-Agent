from __future__ import annotations

from backend.app.tools.calculators import (
    TurnoverComponent,
    compute_aggregate_turnover,
    compute_gst_split,
    compute_rule37_reversal,
    compute_rule89_4_refund,
    evaluate_einvoice_applicability,
    evaluate_time_of_supply,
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


def test_tier_a_fixes_prevent_double_counting_and_include_gst_tax_exclusion():
    reg03 = (
        "A client in Maharashtra earns ₹18 lakh from selling computers and ₹6 lakh from annual maintenance services "
        "(total ₹24 lakh). Which threshold applies—₹20 lakh or ₹40 lakh?"
    )
    out03 = run_deterministic_calculators(reg03)
    assert out03 and out03[0]["result"]["core_turnover_lakh"] == 24.0
    assert out03[0]["result"]["applicable_threshold_lakh"] == 20.0

    reg05 = (
        "A registered person has ₹16 lakh outward taxable supplies, ₹5 lakh inward GTA services taxed under RCM, "
        "and ₹2.88 lakh GST collected on invoices. What is their Section 2(6) aggregate turnover?"
    )
    out05 = run_deterministic_calculators(reg05)
    assert out05 and out05[0]["result"]["core_turnover_lakh"] == 16.0

    reg08 = "A business with ₹80 lakh turnover sells exclusively wholly-exempt goods under GST. Must it obtain registration under Section 22?"
    assert run_deterministic_calculators(reg08) == []


def test_category2_time_of_supply_calculator():
    goods = evaluate_time_of_supply(
        supply_type="goods",
        event_date="2026-12-05",
        advance_payment_date="2026-12-02",
    )
    assert goods["result"]["gst_on_advance_applicable"] is False
    assert goods["result"]["invoice_due_date_removal"] == "2026-12-05"

    svc_late = evaluate_time_of_supply(
        supply_type="services",
        event_date="2026-10-01",
        invoice_date="2026-11-15",
        balance_payment_date="2026-11-25",
    )
    assert svc_late["result"]["invoice_within_prescribed_period"] is False
    assert svc_late["result"]["balance_time_of_supply"] == "2026-10-01"

    rcm_svc = evaluate_time_of_supply(
        supply_type="services",
        invoice_date="2026-07-01",
        balance_payment_date="2026-09-15",
        reverse_charge=True,
    )
    assert rcm_svc["result"]["day_immediately_following_limit"] == "2026-08-31"
    assert rcm_svc["result"]["time_of_supply"] == "2026-08-31"

    missing = evaluate_time_of_supply(supply_type="services")
    assert missing["status"] == "INSUFFICIENT_INPUTS"


def test_dispatcher_ignores_words_ending_in_rs_and_bare_punctuation():
    # Words like "suppliers,", "taxpayers,", "dealers,", "years," plus "Rs., " / "₹," must never raise ValueError
    tricky_query = (
        "For suppliers, dealers, taxpayers, and exporters over recent years, does turnover threshold under "
        "Section 22 registration apply when invoices say Rs., nil or ₹, exempt?"
    )
    assert run_deterministic_calculators(tricky_query) == []

    mixed_valid = (
        "Taxpayers, suppliers, and dealers in Gujarat have ₹28 lakh taxable and ₹10 lakh exempt "
        "plus Maharashtra ₹12 lakh under same PAN for registration turnover threshold."
    )
    res = run_deterministic_calculators(mixed_valid)
    assert res and res[0]["result"]["core_turnover_lakh"] == 50.0
