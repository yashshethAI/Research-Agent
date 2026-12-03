from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.agents.graph import gst_research_graph  # noqa: E402
from backend.app.agents.nodes.synthesize_answer import (  # noqa: E402
    _MAX_PROMPT_EXCERPT_CHARS,
    _prioritize_evidence_for_llm,
)
from backend.app.agents.state import ResearchState  # noqa: E402
from backend.app.core.config import settings  # noqa: E402
from backend.app.llm.factory import llm_factory, research_llm_factory  # noqa: E402
from backend.app.tools.fetcher import FetchedDocument, safe_fetcher  # noqa: E402
from backend.app.tools.grounding import ungrounded_tokens  # noqa: E402
from backend.app.tools.search.mock_adapter import MockSearchAdapter  # noqa: E402
from backend.app.tools.source_validator import source_validator  # noqa: E402

_VERDICT_TAG_LINE_RE = re.compile(
    r"^\*\*[^*]+\*\*\s*\[([A-Z\s]+)\]",
    re.MULTILINE,
)
_SRC_ID_RE = re.compile(r"SRC-\d{3}", re.IGNORECASE)


def parse_must_cite(raw: str | list[str]) -> list[str]:
    """Parses must_cite column into normalized citation strings, ignoring TBD/empty."""
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = [part.strip() for part in re.split(r"[;|]", raw or "")]
    return [item for item in items if item and item.upper() != "TBD"]


def compute_retrieval_recall(
    must_cite: list[str] | str,
    evidence_records: list[dict[str, Any]],
    max_sources: int | None = None,
) -> float:
    """Fraction of must_cite items present in the prioritized evidence passed to the prompt."""
    targets = parse_must_cite(must_cite)
    if not targets:
        return 1.0

    prompt_evidence = _prioritize_evidence_for_llm(
        evidence_records or [],
        limit=max_sources or settings.MAX_EVIDENCE_SOURCES_FOR_LLM,
    )
    corpus_parts: list[str] = []
    for rec in prompt_evidence:
        excerpt = (rec.get("excerpt") or "")[:_MAX_PROMPT_EXCERPT_CHARS]
        corpus_parts.append(f"{rec.get('title', '')} {rec.get('section_or_rule', '')} {excerpt}")
    norm_corpus = re.sub(r"\s+", "", " ".join(corpus_parts)).lower()

    hits = 0
    for item in targets:
        norm_item = re.sub(r"\s+", "", item).lower()
        if norm_item and norm_item in norm_corpus:
            hits += 1
    return hits / len(targets)


def extract_verdict_tag(final_report: str) -> str | None:
    """Extracts the bracketed verdict tag from the first advisory line."""
    m = _VERDICT_TAG_LINE_RE.search((final_report or "").strip())
    if m:
        return m.group(1).strip().upper()
    return None


def compute_verdict_accuracy(expected_verdict: str, final_report: str) -> bool | None:
    """Returns True/False whether rendered verdict matches expected_verdict (None if TBD/empty)."""
    expected = (expected_verdict or "").strip().upper()
    if not expected or expected == "TBD":
        return None
    actual = extract_verdict_tag(final_report)
    if not actual:
        return False
    expected_tag = expected.strip("[]")
    return actual == expected_tag


def count_ungrounded_tokens(
    final_report: str,
    evidence_records: list[dict[str, Any]],
) -> int:
    """Counts ungrounded numeric/date/section tokens across advisory bullets vs cited evidence."""
    by_id: dict[str, dict[str, Any]] = {
        (e.get("source_id") or "").upper(): e
        for e in (evidence_records or [])
        if e.get("source_id")
    }
    by_url: dict[str, dict[str, Any]] = {
        e.get("url", ""): e
        for e in (evidence_records or [])
        if e.get("url")
    }

    total = 0
    for raw_line in (final_report or "").splitlines():
        line = raw_line.strip()
        if not (line.startswith("- ") or line.startswith("* ")):
            continue
        cited_excerpts: list[str] = []
        seen_ids: set[str] = set()
        for sid in _SRC_ID_RE.findall(line):
            sid_u = sid.upper()
            if sid_u in by_id and sid_u not in seen_ids:
                seen_ids.add(sid_u)
                cited_excerpts.append(by_id[sid_u].get("excerpt") or "")
        for url, rec in by_url.items():
            if url and url in line:
                sid_u = (rec.get("source_id") or url).upper()
                if sid_u not in seen_ids:
                    seen_ids.add(sid_u)
                    cited_excerpts.append(rec.get("excerpt") or "")
        total += len(ungrounded_tokens(line, cited_excerpts))
    return total


def _load_validated_rows(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        return []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [
            row for row in reader
            if (row.get("status") or "").strip().lower() == "validated"
        ]


class _MockEvalPlannerLLM:
    async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
        return SimpleNamespace(
            content=json.dumps({
                "gst_topics": ["GST Statutory Provision"],
                "financial_year": "FY 2026-27",
                "taxpayer_type": "Regular Registered Taxable Person",
                "target_sections": [],
                "needs_clarification": False,
                "clarification_question": "",
                "missing_facts": [],
                "search_queries": ["Section 16(4) CGST Act ITC time limit"],
                "time_range": None,
            })
        )


class _MockEvalAnswerLLM:
    async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
        return SimpleNamespace(
            content=json.dumps({
                "verdict": "CONDITIONAL",
                "verdict_family": "action",
                "why_yes": [{"text": "Evaluated against retrieved GST sources.", "src": ["SRC-001"]}],
                "why_no": [{"text": "Subject to statutory conditions in retrieved provisions.", "src": ["SRC-001"]}],
                "compliance": [],
            })
        )


async def _run_row(row: dict[str, str], live: bool) -> dict[str, Any]:
    question = (row.get("question") or "").strip()
    state = ResearchState(
        conversation_id=f"eval-{uuid.uuid4().hex[:8]}",
        research_id=f"eval-res-{uuid.uuid4().hex[:8]}",
        query=question,
    )

    if live:
        final_state = await gst_research_graph.ainvoke(state)
    else:
        orig_provider = settings.SEARCH_PROVIDER
        orig_llm_cfg = llm_factory.is_configured
        orig_rllm_cfg = research_llm_factory.is_configured
        orig_llm_get = llm_factory.get_chat_model
        orig_rllm_get = research_llm_factory.get_chat_model
        orig_fetch = safe_fetcher.fetch
        orig_validate = source_validator.validate_url

        snippet_by_url = {item["url"]: item["snippet"] for item in MockSearchAdapter.SAMPLE_DATA}

        async def _mock_fetch(url: str, allow_unverified: bool = False) -> FetchedDocument:
            body = snippet_by_url.get(url, "GST statutory provision text.")
            html = f"<html><body><h1>GST Source</h1><p>{body}</p></body></html>".encode("utf-8")
            return FetchedDocument(
                url=url,
                content=html,
                content_type="text/html",
                status_code=200,
                sha256_hash=f"mock-{abs(hash(url)) % 1000000:06d}",
                file_path="",
            )

        settings.SEARCH_PROVIDER = "mock"
        llm_factory.is_configured = lambda: True  # type: ignore[method-assign]
        research_llm_factory.is_configured = lambda: True  # type: ignore[method-assign]
        llm_factory.get_chat_model = lambda **kwargs: _MockEvalAnswerLLM()  # type: ignore[method-assign]
        research_llm_factory.get_chat_model = lambda **kwargs: _MockEvalPlannerLLM()  # type: ignore[method-assign]
        safe_fetcher.fetch = _mock_fetch  # type: ignore[method-assign]
        source_validator.validate_url = lambda url, allow_unverified=False: (True, "mock")  # type: ignore[method-assign]
        try:
            final_state = await gst_research_graph.ainvoke(state)
        finally:
            settings.SEARCH_PROVIDER = orig_provider
            llm_factory.is_configured = orig_llm_cfg  # type: ignore[method-assign]
            research_llm_factory.is_configured = orig_rllm_cfg  # type: ignore[method-assign]
            llm_factory.get_chat_model = orig_llm_get  # type: ignore[method-assign]
            research_llm_factory.get_chat_model = orig_rllm_get  # type: ignore[method-assign]
            safe_fetcher.fetch = orig_fetch  # type: ignore[method-assign]
            source_validator.validate_url = orig_validate  # type: ignore[method-assign]

    state_dict = final_state if isinstance(final_state, dict) else final_state.model_dump()
    evidence = state_dict.get("evidence_records") or []
    report = state_dict.get("final_report") or ""

    recall = compute_retrieval_recall(row.get("must_cite") or "", evidence)
    verdict_ok = compute_verdict_accuracy(row.get("expected_verdict") or "", report)
    ungrounded_cnt = count_ungrounded_tokens(report, evidence)

    return {
        "id": row.get("id") or "",
        "question": question,
        "expected_verdict": row.get("expected_verdict") or "",
        "actual_verdict": extract_verdict_tag(report),
        "verdict_correct": verdict_ok,
        "retrieval_recall": recall,
        "ungrounded_tokens": ungrounded_cnt,
        "evidence_count": len(evidence),
    }


async def run_evaluation(
    csv_path: Path,
    output_dir: Path,
    live: bool = False,
) -> dict[str, Any]:
    rows = _load_validated_rows(csv_path)
    results: list[dict[str, Any]] = []
    for row in rows:
        results.append(await _run_row(row, live=live))

    verdict_evals = [r["verdict_correct"] for r in results if r["verdict_correct"] is not None]
    summary = {
        "timestamp": datetime.now(UTC).isoformat(),
        "mode": "live" if live else "mock",
        "csv_path": str(csv_path),
        "total_validated": len(results),
        "mean_retrieval_recall": (
            sum(r["retrieval_recall"] for r in results) / len(results) if results else None
        ),
        "verdict_accuracy": (
            sum(1 for v in verdict_evals if v) / len(verdict_evals) if verdict_evals else None
        ),
        "total_ungrounded_tokens": sum(r["ungrounded_tokens"] for r in results),
        "rows": results,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_file = output_dir / f"{ts_slug}.json"
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    summary["output_file"] = str(out_file)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate GST Practice Copilot against gold questions.")
    parser.add_argument("--csv", type=Path, default=_REPO_ROOT / "eval" / "gold_questions.csv")
    parser.add_argument("--output-dir", type=Path, default=_REPO_ROOT / "eval" / "results")
    parser.add_argument("--live", action="store_true", help="Use live configured LLM & search instead of mock mode.")
    args = parser.parse_args()

    summary = asyncio.run(run_evaluation(args.csv, args.output_dir, live=args.live))
    print(
        f"Gold Eval ({summary['mode']}): validated={summary['total_validated']}, "
        f"recall={summary['mean_retrieval_recall']}, "
        f"verdict_acc={summary['verdict_accuracy']}, "
        f"ungrounded={summary['total_ungrounded_tokens']} -> {summary['output_file']}"
    )


if __name__ == "__main__":
    main()
