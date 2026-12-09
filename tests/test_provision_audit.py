from __future__ import annotations

from backend.app.tools.provision_audit import (
    anchor_matches_record,
    extract_allowed_provisions,
    extract_provision_mentions,
    find_unretrieved_provisions,
)


def test_extract_provision_mentions_handles_plurals_shorthand_and_finance_act():
    text = (
        "Under Sections 16(4) and 16(5) read with Sec. 17(5)(h), R. 44(6), "
        "s.7(1)(d), Notification 10/2023-CT, Circular 211/5/2024-GST, and "
        "Section 154 Finance Act, 2026."
    )
    mentions = extract_provision_mentions(text)
    keys = {(m["kind"], m["key"]) for m in mentions}
    assert ("section", "16(4)") in keys
    assert ("section", "16(5)") in keys
    assert ("section", "17(5)(h)") in keys
    assert ("section", "7(1)(d)") in keys
    assert ("rule", "44(6)") in keys
    assert ("notification", "10/2023") in keys
    assert ("circular", "211/5/2024") in keys
    assert ("finance_act_section", "154|fa:2026") in keys


def test_exact_subclause_matching_prevents_clause_and_cross_record_hallucinations():
    records = [
        {
            "source_id": "SRC-001",
            "title": "Section 16 Summary",
            "section_or_rule": "Section 16(4)",
            "excerpt": "Section 16(4) fixes the return filing time limit. Also Rule 36(5) does not apply.",
        },
        {
            "source_id": "SRC-002",
            "title": "Section 7",
            "section_or_rule": "Section 7",
            "excerpt": "7. Scope of supply.\n(1) For the purposes of this Act, the expression supply includes...",
        },
    ]

    # Section 16(4) and Rule 36(5) exist verbatim; Section 16(5) and s.7(1)(d) and Finance Act 2026 do not
    draft = (
        "Under Section 16(4) and Section 16(5), plus s.7(1)(d), Rule 36(5), "
        "Rule 14A, and Section 154 Finance Act 2026."
    )
    missing = find_unretrieved_provisions(draft, records)
    missing_keys = {(m["kind"], m["key"]) for m in missing}
    assert ("section", "16(4)") not in missing_keys
    assert ("rule", "36(5)") not in missing_keys
    assert ("section", "16(5)") in missing_keys
    assert ("section", "7(1)(d)") in missing_keys
    assert ("rule", "14a") in missing_keys
    assert ("finance_act_section", "154|fa:2026") in missing_keys


def test_bare_act_cooccurrence_matches_inside_same_record_and_builds_allowlist():
    records = [
        {
            "source_id": "SRC-001",
            "title": "Section 16",
            "section_or_rule": "Section 16",
            "excerpt": (
                "16. Eligibility and conditions for taking input tax credit.\n"
                "(4) A registered person shall not be entitled to take input tax credit...\n"
                "(5) Notwithstanding anything contained in sub-section (4), for FY 2017-18 to 2020-21..."
            ),
        }
    ]
    allowed = extract_allowed_provisions(records)
    assert "Section 16(4)" in allowed
    assert "Section 16(5)" in allowed
    assert find_unretrieved_provisions("Relief under Section 16(5) overrides Section 16(4).", records) == []


def test_anchor_matches_record_catches_act_and_section_mismatch():
    igst_record = {
        "source_id": "SRC-001",
        "title": "IGST Section 20",
        "section_or_rule": "Section 20",
        "excerpt": "Provisions of CGST/IGST under IGST Act Section 20 application of provisions.",
    }
    igst_only_record = {
        "source_id": "SRC-002",
        "title": "IGST Section 13(8)(b)",
        "section_or_rule": "Section 13(8)(b)",
        "excerpt": "Under Section 13(8)(b) of the IGST Act, place of supply of intermediary services.",
    }
    assert anchor_matches_record("CGST Section 22", igst_only_record) is False
    assert anchor_matches_record("CGST Act", igst_only_record) is False
    assert anchor_matches_record("IGST Section 13(8)(b)", igst_only_record) is True
    assert anchor_matches_record("Section 20", igst_record) is True


def test_spaced_subclause_and_quoted_definition_matching():
    kanoon_snippet_record = {
        "source_id": "SRC-004",
        "title": "Section 2 (30) in The Central Goods and Services Tax Act, 2017",
        "section_or_rule": "Section 2",
        "excerpt": (
            'Union of India - Subsection Section 2 (30) in The Central Goods and Services Tax Act, 2017 '
            '(30) "composite supply" means a supply made by a taxable person...'
        ),
    }
    bare_act_def_record = {
        "source_id": "SRC-001",
        "title": "Section 2",
        "section_or_rule": "Section 2",
        "excerpt": 'Section 2.\nDefinitions.-\n(30) "composite supply" means a supply naturally bundled.',
    }

    assert find_unretrieved_provisions("Defined under Section 2(30).", [kanoon_snippet_record]) == []
    assert find_unretrieved_provisions("Defined under Section 2(30).", [bare_act_def_record]) == []
    assert "Section 2(30)" in extract_allowed_provisions([kanoon_snippet_record])
    # Unretrieved sibling sub-clause still rejected cleanly
    assert len(find_unretrieved_provisions("Defined under Section 2(31).", [kanoon_snippet_record])) == 1
