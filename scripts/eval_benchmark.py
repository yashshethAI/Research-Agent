from __future__ import annotations

import argparse
import json
import re
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_TAG_LEAK_RE = re.compile(
    r"\[(?:PERMITTED|NOT PERMITTED|PERMITTED SUBJECT TO CONDITIONS|"
    r"APPLICABLE|NOT APPLICABLE|APPLICABLE SUBJECT TO CONDITIONS|"
    r"FURTHER VERIFICATION REQUIRED)\]",
    re.IGNORECASE,
)
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(https?://[^)\s]+\)")


def _post_chat(base_url: str, query: str, timeout: int = 240) -> tuple[dict[str, Any], int]:
    url = f"{base_url.rstrip('/')}/api/v1/chat"
    payload = json.dumps({"query": query, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    dur_ms = int((time.perf_counter() - t0) * 1000)
    return body, dur_ms


def _score_case(case: dict[str, Any], resp: dict[str, Any], dur_ms: int) -> dict[str, Any]:
    answer = str(resp.get("answer") or "")
    answer_l = answer.lower()
    needs_clar = bool(resp.get("needs_clarification"))
    conf = resp.get("confidence_score")
    verif = str(resp.get("verification_status") or "")
    first_line = (answer.splitlines()[0] if answer.splitlines() else "").strip()

    is_unresolved = needs_clar or "further verification required" in first_line.lower() or not answer.strip()
    has_tag_leak = bool(_TAG_LEAK_RE.search(answer))
    md_links = len(_MD_LINK_RE.findall(answer))

    any_hits = [k for k in case.get("must_include_any", []) if k.lower() in answer_l]
    prov_hits = [p for p in case.get("must_include_provisions", []) if p.lower() in answer_l]
    exc_hits = [e for e in case.get("must_include_exceptions_or_dates", []) if e.lower() in answer_l]
    forbidden_hits = [f for f in case.get("forbidden_claims", []) if f.lower() in answer_l]

    if case.get("expect_clarification"):
        passed = needs_clar or bool(any_hits)
        definitively_wrong = not needs_clar and bool(forbidden_hits)
    elif case.get("expected_headline") == "Further Verification Required":
        passed = bool(any_hits) and not forbidden_hits
        definitively_wrong = not is_unresolved and bool(forbidden_hits)
    else:
        has_core = bool(any_hits) if case.get("must_include_any") else True
        provs_req = case.get("must_include_provisions", [])
        has_prov = (len(prov_hits) >= 1) if provs_req else True
        passed = (not is_unresolved) and has_core and has_prov and (not forbidden_hits)
        definitively_wrong = (not is_unresolved) and (bool(forbidden_hits) or not has_core)

    return {
        "id": case["id"],
        "category": case.get("category", ""),
        "passed": passed,
        "definitively_wrong": definitively_wrong,
        "unresolved": is_unresolved,
        "has_tag_leak": has_tag_leak,
        "md_links": md_links,
        "confidence_score": conf,
        "verification_status": verif,
        "answer_chars": len(answer),
        "answer_words": len(answer.split()),
        "duration_ms": dur_ms,
        "any_hits": any_hits,
        "prov_hits": prov_hits,
        "exc_hits": exc_hits,
        "forbidden_hits": forbidden_hits,
        "first_line": first_line[:120],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate GST Practice Copilot against audit benchmark suite.")
    parser.add_argument("--suite", default="tests/benchmarks/gst_audit_suite.json", help="Path to suite JSON")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Backend base URL")
    parser.add_argument("--ids", default="", help="Comma-separated case IDs to run (default: all)")
    parser.add_argument("--out", default="", help="Optional JSON output report path")
    args = parser.parse_args()

    cases: list[dict[str, Any]] = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    if args.ids.strip():
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        cases = [c for c in cases if c["id"] in wanted]

    results: list[dict[str, Any]] = []
    for case in cases:
        print(f"Running {case['id']} ({case.get('category', '')})...")
        try:
            resp, dur_ms = _post_chat(args.base_url, case["query"])
            row = _score_case(case, resp, dur_ms)
        except (urllib.error.URLError, TimeoutError, Exception) as exc:
            row = {
                "id": case["id"],
                "category": case.get("category", ""),
                "passed": False,
                "definitively_wrong": False,
                "unresolved": True,
                "error": str(exc),
                "answer_chars": 0,
                "answer_words": 0,
                "duration_ms": 0,
            }
        results.append(row)

    total = len(results) or 1
    correct = sum(1 for r in results if r.get("passed"))
    wrong_def = sum(1 for r in results if r.get("definitively_wrong"))
    unresolved = sum(1 for r in results if r.get("unresolved"))
    tag_leaks = sum(1 for r in results if r.get("has_tag_leak"))
    with_links = sum(1 for r in results if (r.get("md_links") or 0) > 0)
    chars_list = [r["answer_chars"] for r in results if r.get("answer_chars", 0) > 0]
    lat_list = [r["duration_ms"] for r in results if r.get("duration_ms", 0) > 0]

    summary = {
        "total_cases": len(results),
        "correct_count": correct,
        "correct_pct": round(100 * correct / total, 1),
        "definitively_wrong_count": wrong_def,
        "definitively_wrong_pct": round(100 * wrong_def / total, 1),
        "unresolved_count": unresolved,
        "unresolved_pct": round(100 * unresolved / total, 1),
        "tag_leaks": tag_leaks,
        "cited_responses": with_links,
        "median_chars": int(statistics.median(chars_list)) if chars_list else 0,
        "median_duration_ms": int(statistics.median(lat_list)) if lat_list else 0,
    }

    print("\n=== Benchmark Summary ===")
    print(json.dumps(summary, indent=2))
    print("\n| ID | Passed | Def. Wrong | Unresolved | Conf | Verif | Links | Chars | Head |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in results:
        print(
            f"| {r['id']} | {r.get('passed')} | {r.get('definitively_wrong')} | {r.get('unresolved')} | "
            f"{r.get('confidence_score')} | {r.get('verification_status')} | {r.get('md_links', 0)} | "
            f"{r.get('answer_chars', 0)} | {r.get('first_line', '')[:45]} |"
        )

    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
