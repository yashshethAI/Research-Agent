from __future__ import annotations

from backend.app.tools.evidence_extractor import (
    compile_relevant_evidence,
    detect_spa_shell,
    normalize_llm_search_queries,
    rerank_search_results,
)
from backend.app.tools.search.base import SearchResult


def test_normalize_llm_search_queries_strips_site_and_pii():
    raw = [
        "Section 16(4) ITC time limit for 27AABCU9603R1ZN site:taxinformation.cbic.gov.in",
        "Can a registered taxpayer in India claim input tax credit on motor vehicle repair services under Section 17(5)?",
    ]
    cleaned = normalize_llm_search_queries(raw, max_queries=4, max_words=8)
    assert len(cleaned) == 2
    assert "site:" not in cleaned[0].lower()
    assert "27AABCU9603R1ZN" not in cleaned[0]
    assert "[REDACTED_GSTIN]" in cleaned[0]
    assert len(cleaned[1].split()) <= 8


def test_compile_relevant_evidence_finds_deep_passages_past_1500_chars():
    preamble = "MINISTRY OF FINANCE GAZETTE HEADER BOILERPLATE. " * 60  # > 2900 chars
    deep_clause = (
        "Vide Notification No. 19/2025-Central Tax (Rate) dated 31 December 2025, "
        "Section 15(5) of the CGST Act, 2017 and Rule 31D govern Retail Sale Price valuation."
    )
    trailing = " Additional procedural annexure text." * 40
    full_text = f"{preamble}\n\n{deep_clause}\n\n{trailing}"

    records = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://taxinformation.cbic.gov.in/notifications/rates",
                "title": "Rate Rationalization Notification",
                "text": full_text,
                "doc_type": "Official Notification",
                "fetch_status": "fetched",
                "sha256_hash": "abc123456",
            }
        ],
        query="Explain Rule 31D and Section 15(5) valuation changes",
        research_plan={"target_sections": ["Section 15(5)", "Rule 31D"]},
        tier="official",
    )

    assert len(records) == 1
    rec = records[0]
    assert rec["verified"] is True
    assert rec["source_tier"] == "official"
    assert "Notification No. 19/2025-Central Tax (Rate)" in rec["excerpt"]
    assert "Rule 31D" in rec["excerpt"]
    assert rec["document_date"] == "31 December 2025"


def test_compile_relevant_evidence_marks_snippet_and_unverified_false():
    records = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://www.cbic.gov.in/doc.pdf",
                "title": "CBIC Circular",
                "text": "Section 16(2) conditions apply.",
                "fetch_status": "snippet_only",
                "sha256_hash": "snip123",
            },
            {
                "url": "https://randomblog.example/gst",
                "title": "Blog explainer",
                "text": "Section 16(2) explanation on blog.",
                "fetch_status": "fetched",
                "sha256_hash": "blog123",
            },
        ],
        query="Section 16(2) conditions",
        tier="unverified_fallback",
    )
    assert records[0]["verified"] is False
    assert records[1]["verified"] is False


def test_detect_spa_shell_and_rerank():
    assert detect_spa_shell("<html><body><app-root></app-root>Enable JavaScript</body></html>", "Enable JavaScript") is True
    assert (
        detect_spa_shell(
            "<html><body><div>53rd GST Council Meeting</div></body></html>",
            "Skip to Main Content\nRTI\nFAQs\n### 53rd GST Council Meeting\n### Archives\n### Useful Links\n### Contact GST Council\nAddress: 5th Floor\nPage last updated on :27/11/2026",
        )
        is True
    )
    assert detect_spa_shell("<html><body><p>Full statutory text...</p></body></html>", "Full statutory text " * 30) is False

    hits = [
        SearchResult(
            title="Blog post on GST",
            url="https://cleartax.in/s/gst-blog",
            snippet="General summary",
            domain="cleartax.in",
            score=9.0,
        ),
        SearchResult(
            title="CBIC Circular 211/5/2024 on Section 16(5)",
            url="https://www.cbic.gov.in/circular-211.pdf",
            snippet="Clarification on Section 16(5) time limit",
            domain="www.cbic.gov.in",
            score=4.0,
        ),
    ]
    ranked = rerank_search_results(hits, query="Section 16(5) Circular 211", target_terms=["Section 16(5)"])
    assert ranked[0].domain == "www.cbic.gov.in"


def test_detect_error_or_404_page():
    from backend.app.tools.evidence_extractor import detect_error_or_404_page

    assert detect_error_or_404_page("Taxmann - Page Not Found", "Sorry, the page you requested was not found.") is True
    assert detect_error_or_404_page("Section 17(5) CGST Act", "Motor vehicles blocked credit under Section 17(5)(a).") is False


def test_extract_passages_prefers_operative_clause_over_amendment_footnote():
    from backend.app.tools.evidence_extractor import extract_relevant_passages

    sec16_text = (
        "Section 16. Eligibility and conditions for taking input tax credit.\n\n"
        "(1) Every registered person shall be entitled to take credit of input tax charged on any supply.\n\n"
        "(2) Notwithstanding anything contained in this section, no registered person shall be entitled to credit "
        "unless he is in possession of a tax invoice and has received the goods or services. "
        + ("Additional conditions under clause (aa) and clause (ba) apply for GSTR-2B matching. " * 14)
        + "\n\n(4) A registered person shall not be entitled to take input tax credit in respect of any invoice "
        "or debit note for supply of goods or services or both after the thirtieth day of November following the "
        "end of financial year to which such invoice or debit note pertains, or furnishing of the relevant annual return, whichever is earlier.\n\n"
        "1. Inserted vide Notification No. 39/2021-C.T. dated 21.12.2021.\n"
        "6. Substituted (w.e.f. 1st October, 2022 vide Notification No. 18/2022-CT dated 28.09.2022) by s. 100 of The Finance Act 2022 "
        "for 'due date of furnishing of the return under section 39 for the month of September'."
    )

    excerpt = extract_relevant_passages(
        sec16_text,
        query="What is the time limit for claiming ITC under Section 16(4)?",
        target_terms=["Section 16(4)"],
        max_total_chars=1500,
    )
    assert "thirtieth day of November" in excerpt


def test_sufficiency_deduplicates_mirrored_cbic_views_and_checks_threshold_delegation():
    from backend.app.tools.evidence_extractor import compile_relevant_evidence, is_evidence_sufficient

    rule48_body = (
        "Rule 48. Manner of issuing invoice.\n\n"
        "(4) The invoice shall be prepared by such class of registered persons as may be notified by the Government, "
        "on the recommendations of the Council, by obtaining an Invoice Reference Number on the Common Portal."
    )
    records = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter6/rule48_v1.00.html",
                "title": "Rule 48",
                "text": rule48_body,
                "fetch_status": "fetched",
                "sha256_hash": "hash-html-r48",
            },
            {
                "url": "https://taxinformation.cbic.gov.in/content-page/explore-rules/1000139/1000001",
                "title": "Explore",
                "text": f">> GST Rules\nCentral Goods and Services Tax Rules, 2017\n{rule48_body}",
                "fetch_status": "fetched",
                "sha256_hash": "hash-spa-r48",
            },
        ],
        query="A company has an aggregate turnover of ₹7 crore. Is e-invoicing mandatory?",
        research_plan={"target_sections": ["Rule 48(4)"]},
        tier="official",
    )

    sufficient, reason = is_evidence_sufficient(
        records,
        query="A company has an aggregate turnover of ₹7 crore. Is e-invoicing mandatory?",
        research_plan={"target_sections": ["Rule 48(4)"]},
        min_sources=2,
    )
    assert sufficient is False
    assert "delegates thresholds" in reason or "Only 1 relevant unique" in reason


def test_sufficiency_allows_substantive_snippet_fallback_only_when_enabled():
    from backend.app.tools.evidence_extractor import compile_relevant_evidence, is_evidence_sufficient

    records = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://www.taxmann.com/post/blog/rule-86a-negative-blocking",
                "title": "Rule 86A Negative Blocking High Court Judgment",
                "text": (
                    "High Courts held that Rule 86A of the CGST Rules only permits blocking credit actually "
                    "available in the electronic credit ledger and does not authorize negative blocking."
                ),
                "source_tier": "verified_secondary",
                "fetch_status": "snippet_only",
                "sha256_hash": "snippet-86a",
            }
        ],
        query="Can an officer negative block electronic credit ledger under Rule 86A?",
        research_plan={"target_sections": ["Rule 86A"]},
        tier="verified_secondary",
    )

    strict_ok, _ = is_evidence_sufficient(
        records,
        query="Can an officer negative block electronic credit ledger under Rule 86A?",
        research_plan={"target_sections": ["Rule 86A"]},
        allow_snippet_fallback=False,
    )
    assert strict_ok is False

    fallback_ok, reason = is_evidence_sufficient(
        records,
        query="Can an officer negative block electronic credit ledger under Rule 86A?",
        research_plan={"target_sections": ["Rule 86A"]},
        allow_snippet_fallback=True,
    )
    assert fallback_ok is True
    assert "snippet fallback" in reason


def test_extract_passages_retains_proviso_and_detects_effective_date():
    from backend.app.tools.evidence_extractor import (
        assess_evidence_requirements,
        compile_relevant_evidence,
        extract_relevant_passages,
    )

    rule138_text = (
        "Rule 138. Information to be furnished prior to commencement of movement of goods.\n\n"
        "(1) Every registered person who causes movement of goods of consignment value exceeding fifty thousand rupees "
        "in relation to a supply or for reasons other than supply shall furnish information electronically in Part A of FORM GST EWB-01.\n\n"
        + ("Standard portal transporter assignment workflow and procedural sub-steps for normal supplies. " * 22)
        + "\n\nProvided also that where goods are sent by a principal located in one State or Union territory to a job worker "
        "located in any other State or Union territory, the e-way bill shall be generated either by the principal or the job worker, "
        "irrespective of the value of the consignment."
    )

    excerpt = extract_relevant_passages(
        rule138_text,
        query="Goods sent from Surat to a job worker in Mumbai worth ₹35,000. Is e-way bill mandatory?",
        target_terms=["Rule 138(1)"],
        max_total_chars=1300,
    )
    assert "irrespective of the value of the consignment" in excerpt

    notif_text = (
        "Notification No. 04/2026-Central Tax dated 26 October, 2026. "
        "Self-invoicing IRN requirements for domestic RCM and import of services shall come into force on 1 January 2027."
    )
    recs = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://www.cbic.gov.in/notif-04-2026.pdf",
                "title": "Notification 04/2026-CT",
                "text": notif_text,
                "fetch_status": "fetched",
                "sha256_hash": "hash-0426",
            }
        ],
        query="Are RCM self-invoices subject to e-invoicing in December 2026?",
        research_plan={
            "target_sections": ["Rule 48(4)"],
            "verification_requirements": ["effective date", "turnover threshold"],
        },
        tier="official",
    )
    assert recs[0]["document_date"] == "26 October, 2026"
    assert recs[0]["effective_date"] == "1 January 2027"

    undated_recs = compile_relevant_evidence(
        parsed_docs=[
            {
                "url": "https://taxinformation.cbic.gov.in/rule48.html",
                "title": "Rule 48",
                "text": (
                    "Rule 48(4) invoice generation applies to notified registered persons with aggregate turnover "
                    "exceeding ₹5 crore under GST e-invoicing notifications for B2B supplies and export transactions."
                ),
                "fetch_status": "fetched",
                "sha256_hash": "hash-r48-undated",
            },
            {
                "url": "https://www.cbic.gov.in/faq-einvoice.pdf",
                "title": "CBIC e-Invoicing FAQ",
                "text": (
                    "E-invoicing under Rule 48(4) covers B2B supplies when aggregate turnover exceeds ₹5 crore. "
                    "Refer to GST portal advisories regarding recipient-generated RCM self-invoice clarifications."
                ),
                "fetch_status": "fetched",
                "sha256_hash": "hash-faq-r48",
            },
        ],
        query="Is e-invoicing applicable for RCM self-invoices in December 2026?",
        research_plan={
            "target_sections": ["Rule 48(4)"],
            "verification_requirements": ["effective date"],
        },
        tier="official",
    )
    gap_check = assess_evidence_requirements(
        undated_recs,
        query="Is e-invoicing applicable for RCM self-invoices in December 2026?",
        research_plan={"target_sections": ["Rule 48(4)"], "verification_requirements": ["effective date"]},
    )
    assert gap_check["sufficient"] is False
    assert "effective_date" in gap_check["missing_requirements"]
    assert gap_check["gap_queries"]

