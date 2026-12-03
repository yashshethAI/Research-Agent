from __future__ import annotations

from datetime import date

from backend.app.knowledge.chunker import chunk_legal_document, detect_document_archetype


def test_bare_act_parent_child_preserves_stem_and_separates_historical_footnote():
    sample_act = """Section 17. Apportionment of credit and blocked credits.
(5) Notwithstanding anything contained in sub-section (1) of section 16 and sub-section (1) of section 18, input tax credit shall not be available in respect of the following, namely:—
(a) motor vehicles for transportation of persons having approved seating capacity of not more than thirteen persons (including the driver), except when they are used for making the following taxable supplies, namely:—
(A) further supply of such motor vehicles; or
(B) transportation of passengers; or
(C) imparting training on driving such motor vehicles.
Provided that the input tax credit in respect of such motor vehicles shall be available where used for specified taxable supplies.

1. Substituted by Finance Act, 2022, w.e.f. 1-10-2022, for "motor vehicles and other conveyances except when used for specified purposes".
"""
    doc = chunk_legal_document(
        doc_id="doc-1",
        title="CGST Act, 2017",
        text=sample_act,
        max_parent_chars=3500,
    )
    assert doc.archetype == "bare_act"
    assert len(doc.parents) >= 1
    assert "Substituted w.e.f. 1-10-2022" in doc.parents[0].effective_date_note

    active_chunks = [c for c in doc.chunks if c.chunk_role != "historical_version"]
    hist_chunks = [c for c in doc.chunks if c.chunk_role == "historical_version"]

    assert len(hist_chunks) == 1
    assert hist_chunks[0].valid_to == date(2022, 10, 1)
    assert "motor vehicles and other conveyances" in hist_chunks[0].content

    proviso_chunks = [c for c in active_chunks if c.chunk_role == "proviso"]
    assert proviso_chunks
    # Stem must be embedded inside retrieval_text so proviso is never orphaned
    assert "Stem:" in proviso_chunks[0].retrieval_text
    assert "Section 17" in proviso_chunks[0].section_or_rule


def test_rate_table_carries_forward_headers_across_pages():
    tables = [
        [
            ["Sl. No.", "Heading / HSN", "Description of Services", "Rate (%)", "Condition"],
            ["1", "9954", "Construction services of complex", "12%", "No ITC on inputs"],
        ],
        [
            ["Sl. No.", "Heading / HSN", "Description of Services", "Rate (%)", "Condition"],
            ["2", "9963", "Accommodation, food and beverage", "5%", "Without ITC"],
        ],
    ]
    doc = chunk_legal_document(
        doc_id="doc-2",
        title="Notification No. 11/2017-Central Tax (Rate)",
        text="In exercise of the powers conferred by sub-section (1) of section 9...",
        tables=tables,
    )
    assert doc.archetype == "rate_notification"
    table_chunks = [c for c in doc.chunks if c.chunk_role == "table_row"]
    assert len(table_chunks) == 2
    assert "HSN" in table_chunks[1].content
    assert "9963" in table_chunks[1].content
    assert "Without ITC" in table_chunks[1].content


def test_circular_keeps_issue_and_clarification_atomic():
    tables = [
        [
            ["S. No.", "Issue", "Clarification"],
            [
                "1",
                "Whether Section 16(5) applies to pending rectification?",
                "Yes, Circular No. 237/31/2024-GST clarifies special rectification under Section 161 applies.",
            ],
        ]
    ]
    doc = chunk_legal_document(
        doc_id="doc-3",
        title="Circular No. 237/31/2024-GST",
        text="Subject: Clarification regarding implementation of Section 16(5) and Section 16(6) of CGST Act.",
        tables=tables,
    )
    assert doc.archetype == "circular"
    qa_chunks = [c for c in doc.chunks if c.chunk_role == "circular_qa"]
    assert len(qa_chunks) == 1
    assert "Issue:" in qa_chunks[0].content
    assert "Clarification:" in qa_chunks[0].content
    assert any(lnk.target_entity == "Section 16(5)" for lnk in doc.links)


def test_case_law_tags_petitioner_arguments_separately_from_held():
    judgment = """Headnote
Input tax credit under Section 16(2)(aa) cannot be denied without opportunity of hearing.

Submissions for the Petitioner
Learned counsel for the petitioner submitted that bona fide buyers cannot verify supplier GSTR-1 filings in real time.

Held
The writ petition is disposed of directing the adjudicating authority to grant fresh hearing under Section 73.
"""
    assert detect_document_archetype("M/s ABC Traders vs Union of India - High Court", judgment) == "case_law"
    doc = chunk_legal_document(
        doc_id="doc-4",
        title="M/s ABC Traders vs Union of India (Madras High Court)",
        text=judgment,
    )
    assert doc.archetype == "case_law"
    roles = {c.chunk_role: c.retrieval_text for c in doc.chunks}
    assert "petitioner_arg" in roles
    assert "PETITIONER CONTENTION" in roles["petitioner_arg"]
    assert "held" in roles
    assert "COURT HELD" in roles["held"]
