from __future__ import annotations

import json

import pytest

from scripts.eval_gold import (
    compute_retrieval_recall,
    compute_verdict_accuracy,
    count_ungrounded_tokens,
    run_evaluation,
)


def test_compute_retrieval_recall():
    evidence = [
        {
            "source_id": "SRC-001",
            "title": "Section 16 CGST Act",
            "section_or_rule": "Section 16(4)",
            "excerpt": "Section 16(4) and Section 16(5) retrospective relief.",
            "fetch_status": "fetched",
            "source_tier": "official",
            "relevance": 4.0,
        },
        {
            "source_id": "SRC-002",
            "title": "Circular 211/5/2024",
            "section_or_rule": "Circular No. 211/5/2024-GST",
            "excerpt": "Clarifies FY 2017-18 to 2020-21.",
            "fetch_status": "fetched",
            "source_tier": "official",
            "relevance": 3.0,
        },
    ]

    assert compute_retrieval_recall(["Section 16(4)", "211/5/2024"], evidence) == 1.0
    assert compute_retrieval_recall(["Section 16(4)", "Rule 86A"], evidence) == 0.5
    assert compute_retrieval_recall("TBD", evidence) == 1.0


def test_compute_verdict_accuracy():
    report = "**Yes** [PERMITTED]\n\n**Why Yes**\n- Allowed [SRC-001]."
    assert compute_verdict_accuracy("PERMITTED", report) is True
    assert compute_verdict_accuracy("NOT PERMITTED", report) is False
    assert compute_verdict_accuracy("TBD", report) is None


def test_count_ungrounded_tokens():
    evidence = [
        {
            "source_id": "SRC-001",
            "url": "https://taxinformation.cbic.gov.in/rule48.html",
            "excerpt": "Rule 48(4) applies above ₹5 crore at 18 per cent.",
        }
    ]
    clean_report = "**Yes** [APPLICABLE]\n\n**Why Yes**\n- Applies under Rule 48(4) above Rs. 5 crore at 18% [SRC-001]."
    assert count_ungrounded_tokens(clean_report, evidence) == 0

    bad_report = (
        "**Yes** [APPLICABLE]\n\n**Why Yes**\n"
        "- Applies under Section 99(9) above ₹50 crore by 31 December 2025 [SRC-001]."
    )
    assert count_ungrounded_tokens(bad_report, evidence) == 3


@pytest.mark.asyncio
async def test_run_evaluation_mock_mode_skips_draft_and_runs_validated(tmp_path):
    csv_file = tmp_path / "gold.csv"
    csv_file.write_text(
        (
            "id,question,expected_verdict,must_cite,notes,status\n"
            "G-1,Draft question,TBD,TBD,Draft note,draft\n"
            "G-2,What is Section 16(4) ITC time limit?,PERMITTED SUBJECT TO CONDITIONS,Section 16(4),Test validated,validated\n"
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "results"
    summary = await run_evaluation(csv_file, out_dir, live=False)

    assert summary["mode"] == "mock"
    assert summary["total_validated"] == 1
    assert summary["rows"][0]["id"] == "G-2"
    assert summary["rows"][0]["verdict_correct"] is True
    assert summary["rows"][0]["retrieval_recall"] == 1.0
    assert summary["rows"][0]["ungrounded_tokens"] == 0
    saved = list(out_dir.glob("*.json"))
    assert len(saved) == 1
    loaded = json.loads(saved[0].read_text(encoding="utf-8"))
    assert loaded["total_validated"] == 1
