from __future__ import annotations

import pytest
import yaml

from backend.app.knowledge.ingest import (
    ingest_manifest,
    is_portal_table_chrome,
    parse_explicit_effective_date,
    split_legal_text_into_units,
)
from backend.app.knowledge.store import KnowledgeStore, normalize_transaction_date


def test_knowledge_store_temporal_filtering_for_section_13_8_b(tmp_path):
    store = KnowledgeStore(db_path=tmp_path / "test.sqlite")

    feb_hits = store.search(
        "Section 13(8)(b) intermediary services",
        target_citations=["Section 13(8)(b) IGST"],
        transaction_date="2026-02-15",
    )
    assert feb_hits
    assert any("29 March 2026" in h["body_text"] for h in feb_hits)
    assert all(h["effective_to"] is None or h["effective_to"] >= "2026-02-15" for h in feb_hits)

    dec_hits = store.search(
        "Section 13(8)(b) intermediary services",
        target_citations=["Section 13(8)(b) IGST"],
        transaction_date="2026-12-01",
    )
    assert dec_hits
    assert any("omitted with effect from 30 March 2026" in h["body_text"] for h in dec_hits)
    assert all(h["effective_to"] is None or h["effective_to"] >= "2026-12-01" for h in dec_hits)


def test_knowledge_store_expands_provisos_and_companion_notifications(tmp_path):
    store = KnowledgeStore(db_path=tmp_path / "test.sqlite")

    # Section 16(2) automatically pulls 1st proviso (last lot rule) & Rule 37 / Rule 37A
    itc_hits = store.search("goods received in lots instalments", target_citations=["Section 16(2)"], transaction_date="2026-12-01")
    cit_keys = {h["citation_key"] for h in itc_hits}
    assert "section 16(2)" in cit_keys
    assert "section 16(2) first proviso" in cit_keys

    # ECO Notification 34/2023-CT expands to companion Notification 37/2023-CT
    eco_hits = store.search("ECO small goods supplier exemption", target_citations=["Notification 34/2023-CT"], transaction_date="2026-12-01")
    eco_keys = {h["citation_key"] for h in eco_hits}
    assert "notification 34/2023-ct" in eco_keys
    assert "notification 37/2023-ct" in eco_keys


def test_statutory_index_existence_and_trap_detection(tmp_path):
    store = KnowledgeStore(db_path=tmp_path / "test.sqlite")

    valid_unfetched = store.check_citation_existence("Section 31(3)(d)")
    assert valid_unfetched["exists"] is True
    assert valid_unfetched["status"] == "active"

    trap = store.check_citation_existence("Section 2(77)")
    assert trap["status"] == "trap_misattribution"
    assert "Section 8 IGST" in trap["misuse_note"]

    rule_trap = store.check_citation_existence("Rule 46A")
    assert rule_trap["status"] == "trap_misattribution"
    assert "Rule 48(4)" in rule_trap["misuse_note"]


def test_ingest_parser_preserves_provisos_and_never_guesses_effective_date():
    assert parse_explicit_effective_date("Notification issued on 15 October 2025 without commencement clause") == "unknown"
    assert parse_explicit_effective_date("This notification shall come into force on 1st October, 2023.") == "2023-10-01"
    assert normalize_transaction_date("December 2026") == "2026-12-31"
    assert normalize_transaction_date("FY 2025-26") == "2026-03-31"

    sample_act = (
        "Section 16(2) Conditions for credit.\n"
        "(a) tax invoice possession.\n"
        "Provided that where goods against an invoice are received in lots, credit applies on last lot.\n"
        "Explanation 1: Bill-to ship-to counts as receipt."
    )
    units = split_legal_text_into_units(
        sample_act,
        document_id="doc-test",
        act_or_instrument="CGST Act, 2017",
        effective_from="2017-07-01",
    )
    unit_types = [u["unit_type"] for u in units]
    assert "section" in unit_types
    assert "proviso" in unit_types
    assert "explanation" in unit_types
    proviso_unit = next(u for u in units if u["unit_type"] == "proviso")
    assert proviso_unit["parent_unit_id"] == units[0]["unit_id"]


@pytest.mark.asyncio
async def test_ingest_manifest_rejects_chrome_and_supports_local_files(tmp_path):
    assert is_portal_table_chrome(
        "*Amendment history is shown only for certain notifications\nNumber\nDate\nCategory\nFile Size\nDownload\n" + ("X" * 200)
    ) is True

    local_txt = tmp_path / "notif_sample.txt"
    local_txt.write_text(
        "Section 22(1) Liability for registration. "
        "Every supplier shall be liable to be registered in the State from where he makes taxable supply "
        "if his aggregate turnover exceeds twenty lakh rupees.\n"
        "Provided that where the person makes exclusive intra-State supply of goods, Notification 10/2019-CT raises limit to forty lakh rupees.",
        encoding="utf-8",
    )

    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        yaml.safe_dump({
            "category": "registration",
            "sources": [
                {
                    "document_id": "seed-only-doc",
                    "document_type": "ACT",
                    "title": "Curated Seed Entry",
                    "use_curated_seed": True,
                    "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-act",
                },
                {
                    "document_id": "local-notif-doc",
                    "document_type": "NOTIFICATION",
                    "document_number": "Notification 10/2019-CT",
                    "title": "Enhanced Threshold Local Copy",
                    "effective_from": "2019-04-01",
                    "base_citation": "Section 22(1)",
                    "local_path": str(local_txt),
                    "source_url": "https://www.cbic.gov.in/local",
                },
            ],
        }),
        encoding="utf-8",
    )

    store = KnowledgeStore(db_path=tmp_path / "mtest.sqlite", auto_seed=False)
    summary = await ingest_manifest(manifest, store)
    assert summary["processed"] == 2
    assert summary["curated_seed"] == 1
    assert summary["ingested"] == 1
    assert summary["failed"] == 0
    hits = store.search("exclusive intra-State supply forty lakh", transaction_date="2026-12-01")
    assert any("Provided that" in h["body_text"] for h in hits)


def test_benchmark_runner_stateless_ids_and_summary():
    from scripts.run_benchmark import make_benchmark_ids, summarize_benchmark_results

    c1, r1 = make_benchmark_ids("20261204T100000Z", "REG-01")
    c2, r2 = make_benchmark_ids("20261204T110000Z", "REG-01")
    assert c1 != c2
    assert r1 != r2

    summary = summarize_benchmark_results(
        [
            {"latency_ms": 1200, "verification_status": "PASS", "signals": {"automated_provision_score": 10.0, "disallowed_hits": []}},
            {"latency_ms": 800, "verification_status": "WARN", "signals": {"automated_provision_score": 8.0, "disallowed_hits": []}},
        ],
        mode="live",
    )
    assert summary["cases_ok"] == 2
    assert summary["avg_provision_score"] == 9.0
    assert summary["disallowed_trap_hits"] == 0
    assert summary["mean_latency_ms"] == 1000.0


def test_ingest_corpus_direct_url_filter_and_igst_sec7_8_seed(tmp_path):
    from scripts.ingest_corpus import is_direct_statutory_url

    assert is_direct_statutory_url("https://taxinformation.cbic.gov.in/view-pdf/1009812/ENG/Notifications") is True
    assert is_direct_statutory_url("https://gstcouncil.gov.in/sites/default/files/2024-05/gst-ct-37-2023.pdf") is True
    assert is_direct_statutory_url("https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_CGST_act/active/chapter6/section22_v1.00.html") is True
    assert is_direct_statutory_url("https://taxinformation.cbic.gov.in/content-page/explore-act") is False

    store = KnowledgeStore(db_path=tmp_path / "cat2.sqlite")
    igst_hits = store.search("intra-state supply Section 8 IGST Section 7 inter-state", target_citations=["Section 8 IGST"])
    assert any("Section 7 IGST Act" in h["body_text"] and "Section 8 IGST Act" in h["body_text"] for h in igst_hits)

    tos_hits = store.search("Section 13(3) RCM 60 days services", target_citations=["Section 13(2)"])
    assert any("SIXTY (60) days" in h["body_text"] for h in tos_hits)
