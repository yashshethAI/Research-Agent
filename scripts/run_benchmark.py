from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.core.config import settings  # noqa: E402
from backend.app.knowledge.store import get_knowledge_store  # noqa: E402
from benchmarks.baseline_20.rubric import evaluate_text_signals  # noqa: E402


def _load_cases(suite: str) -> list[dict[str, Any]]:
    if suite == "baseline_20":
        path = ROOT_DIR / "benchmarks" / "baseline_20" / "questions.json"
    elif suite == "registration_15":
        path = ROOT_DIR / "benchmarks" / "category_gold" / "registration_15.json"
    elif suite == "time_of_supply_12":
        path = ROOT_DIR / "benchmarks" / "category_gold" / "time_of_supply_12.json"
    else:
        raise ValueError(f"Unknown benchmark suite: {suite}")
    return json.loads(path.read_text(encoding="utf-8"))


def make_benchmark_ids(run_tag: str, case_id: str) -> tuple[str, str]:
    """Builds stateless per-run conversation & research IDs so prior benchmark runs never leak history."""
    clean_tag = run_tag.strip() or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"bench-{clean_tag}-{case_id}", f"res-{clean_tag}-{case_id}"


def summarize_benchmark_results(results: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    """Computes aggregate latency, provision recall, disallowed trap hits, and verification counts."""
    total = len(results)
    if total == 0:
        return {"total_cases": 0}

    latencies = [int(r.get("latency_ms", 0)) for r in results]
    mean_latency = round(sum(latencies) / total, 1)

    if mode == "tier0_offline":
        full_recall = sum(1 for r in results if not r.get("missing_provisions"))
        return {
            "total_cases": total,
            "full_provision_recall_cases": full_recall,
            "mean_latency_ms": mean_latency,
        }

    ok_cases = [r for r in results if not r.get("error")]
    prov_scores = [float((r.get("signals") or {}).get("automated_provision_score", 0.0)) for r in ok_cases]
    trap_hits = sum(len((r.get("signals") or {}).get("disallowed_hits", [])) for r in ok_cases)
    ver_counts: dict[str, int] = {}
    for r in ok_cases:
        vs = str(r.get("verification_status") or "UNKNOWN")
        ver_counts[vs] = ver_counts.get(vs, 0) + 1

    return {
        "total_cases": total,
        "cases_ok": len(ok_cases),
        "cases_failed": total - len(ok_cases),
        "avg_provision_score": round(sum(prov_scores) / len(prov_scores), 2) if prov_scores else 0.0,
        "disallowed_trap_hits": trap_hits,
        "mean_latency_ms": mean_latency,
        "verification_status_counts": ver_counts,
    }


async def _run_single_live(case: dict[str, Any], run_tag: str) -> dict[str, Any]:
    from backend.app.agents.graph import gst_research_graph
    from backend.app.agents.state import ResearchState

    conv_id, res_id = make_benchmark_ids(run_tag, case["id"])
    t0 = time.perf_counter()
    try:
        init_state = ResearchState(
            conversation_id=conv_id,
            research_id=res_id,
            query=case["query"],
        )
        final = await gst_research_graph.ainvoke(init_state)
        dur_ms = int((time.perf_counter() - t0) * 1000)

        report = final.get("final_report", "")
        evidence = final.get("evidence_records", []) or []
        signals = evaluate_text_signals(case, report, evidence)
        tier0_cnt = sum(1 for e in evidence if str(e.get("canonical_key") or "").startswith("tier0:"))
        web_cnt = len(evidence) - tier0_cnt
        ver_res = final.get("verification_result") or {}
        return {
            "id": case["id"],
            "topic": case.get("topic", ""),
            "category": case.get("category", ""),
            "latency_ms": dur_ms,
            "needs_clarification": bool(final.get("needs_clarification")),
            "tier0_sources": tier0_cnt,
            "web_sources": web_cnt,
            "retrieved_source_ids": [e.get("source_id") for e in evidence],
            "calculated_metrics": final.get("calculated_metrics") or [],
            "verification_status": ver_res.get("status"),
            "verification_issues": ver_res.get("issues") or [],
            "confidence_score": (final.get("citation_validation") or {}).get("confidence_score"),
            "node_errors": final.get("node_errors") or [],
            "signals": signals,
            "report_preview": report[:500],
            "report": report,
        }
    except Exception as exc:
        dur_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "id": case["id"],
            "topic": case.get("topic", ""),
            "category": case.get("category", ""),
            "latency_ms": dur_ms,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _run_offline_tier0(cases: list[dict[str, Any]], category_filter: str | None) -> list[dict[str, Any]]:
    store = get_knowledge_store()
    results: list[dict[str, Any]] = []
    for case in cases:
        if category_filter and case.get("category") != category_filter:
            continue
        t0 = time.perf_counter()
        hits = store.search(
            query=case["query"],
            target_citations=case.get("expected_provisions") or [],
            transaction_date=case.get("transaction_date"),
            category=category_filter or case.get("category"),
            limit=5,
        )
        dur_ms = int((time.perf_counter() - t0) * 1000)
        combined = "\n".join(f"{h.get('citation_key', '')} {h.get('body_text', '')}" for h in hits)
        signals = evaluate_text_signals(case, combined, hits)
        results.append({
            "id": case["id"],
            "topic": case.get("topic", ""),
            "category": case.get("category", ""),
            "tier0_hits": len(hits),
            "latency_ms": dur_ms,
            "matched_provisions": signals["matched_provisions"],
            "missing_provisions": signals["missing_provisions"],
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Model-agnostic GST Practice Copilot benchmark runner.")
    parser.add_argument("--suite", default="baseline_20", choices=["baseline_20", "registration_15", "time_of_supply_12"])
    parser.add_argument("--mode", default="tier0_offline", choices=["tier0_offline", "live"])
    parser.add_argument("--category", default=None, help="Filter cases by GST category (e.g. registration)")
    parser.add_argument("--case-id", default=None, help="Run only one case ID (e.g. REG-01)")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of cases to run")
    parser.add_argument("--output", default=None, help="Optional JSON output report path")
    args = parser.parse_args()

    cases = _load_cases(args.suite)
    if args.category:
        cases = [c for c in cases if c.get("category") == args.category]
    if args.case_id:
        cases = [c for c in cases if c.get("id", "").upper() == args.case_id.strip().upper()]
    if args.limit is not None and args.limit > 0:
        cases = cases[: args.limit]

    run_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    store = get_knowledge_store()
    telemetry: dict[str, Any] = {
        "run_tag": run_tag,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "suite": args.suite,
        "mode": args.mode,
        "model_name": settings.LLM_MODEL,
        "research_model_name": settings.RESEARCH_LLM_MODEL or settings.LLM_MODEL,
        "reasoning_effort": settings.LLM_REASONING_EFFORT,
        "temperature": settings.LLM_TEMPERATURE,
        "corpus_snapshot": store.get_snapshot_info(),
    }

    if args.mode == "tier0_offline":
        results = _run_offline_tier0(cases, args.category)
    else:
        async def _run_all() -> list[dict[str, Any]]:
            out = []
            for idx, case in enumerate(cases, start=1):
                print(f"[{idx}/{len(cases)}] Running {case['id']} ({case.get('topic', '')})...", file=sys.stderr, flush=True)
                out.append(await _run_single_live(case, run_tag))
            return out

        results = asyncio.run(_run_all())

    summary = summarize_benchmark_results(results, args.mode)
    payload = {"telemetry": telemetry, "summary": summary, "case_count": len(results), "results": results}
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
