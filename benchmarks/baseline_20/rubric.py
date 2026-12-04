from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Weighted rubric dimensions from the 20-Question Evaluation & Roadmap
RUBRIC_WEIGHTS: dict[str, float] = {
    "conclusion": 0.25,
    "provisions": 0.20,
    "provisos_exceptions": 0.20,
    "amendment_date": 0.15,
    "calculation": 0.10,
    "citations": 0.10,
}


@dataclass
class CaseEvaluation:
    case_id: str
    topic: str
    category: str
    model_name: str
    reasoning_effort: str | None
    temperature: float
    corpus_snapshot: str
    retrieved_source_ids: list[str] = field(default_factory=list)
    latency_ms: int = 0
    dimension_scores: dict[str, float] = field(default_factory=dict)
    weighted_score: float = 0.0
    disallowed_hits: list[str] = field(default_factory=list)
    missing_expected_provisions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def compute_weighted_score(dimension_scores: dict[str, float]) -> float:
    """Computes 0-10 weighted rubric score from 0-10 dimension scores."""
    total = 0.0
    for dim, weight in RUBRIC_WEIGHTS.items():
        raw = float(dimension_scores.get(dim, 0.0))
        clamped = max(0.0, min(10.0, raw))
        total += clamped * weight
    return round(total, 2)


def _normalize_token(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def evaluate_text_signals(case: dict[str, Any], response_text: str, retrieved_sources: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic pre-check of provision recall, disallowed citation traps, and citation presence."""
    body = _normalize_token(response_text)
    expected = case.get("expected_provisions") or []
    disallowed = case.get("disallowed_provisions") or []

    matched_provisions: list[str] = []
    missing_provisions: list[str] = []
    for prov in expected:
        core_num = re.sub(r"\b(?:cgst|igst|sgst|act|rule|notification|circular|entry)\b", "", prov, flags=re.IGNORECASE)
        core_norm = _normalize_token(core_num)
        if _normalize_token(prov) in body or (core_norm and core_norm in body):
            matched_provisions.append(prov)
        else:
            missing_provisions.append(prov)

    disallowed_hits = [trap for trap in disallowed if _normalize_token(trap) in body]

    prov_ratio = len(matched_provisions) / len(expected) if expected else 1.0
    prov_score = max(0.0, min(10.0, round((prov_ratio * 10.0) - (len(disallowed_hits) * 2.5), 2)))

    retrieved_urls = [s.get("url", "") for s in retrieved_sources if s.get("url")]
    citation_score = 10.0 if (retrieved_sources and ("http" in response_text or "SRC-" in response_text or retrieved_urls)) else 0.0

    return {
        "matched_provisions": matched_provisions,
        "missing_provisions": missing_provisions,
        "disallowed_hits": disallowed_hits,
        "automated_provision_score": prov_score,
        "automated_citation_presence_score": citation_score,
    }
