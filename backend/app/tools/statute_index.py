from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

# Shared section/rule extraction regexes used by both understand_query and statute_index
SECTION_REF_RE = re.compile(
    r"(?:Section|Sec\.?)\s*(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)",
    re.IGNORECASE,
)
RULE_REF_RE = re.compile(
    r"(?:Rule|R\.)\s*(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)",
    re.IGNORECASE,
)


def extract_section_and_rule_refs(text: str) -> list[str]:
    """Extracts deduplicated Section X and Rule Y references from text."""
    sections = SECTION_REF_RE.findall(text or "")
    rules = RULE_REF_RE.findall(text or "")
    return [f"Section {s}" for s in dict.fromkeys(sections)] + [
        f"Rule {r}" for r in dict.fromkeys(rules)
    ]


def _normalize_ref(ref: str) -> str:
    s = re.sub(r"\s+", "", (ref or "").strip().lower())
    s = re.sub(r"^sec\.?", "section", s)
    s = re.sub(r"^r\.", "rule", s)
    return s


def _default_index_path() -> Path:
    return Path(settings.DATA_DIR) / "statute_index.json"


def _entry_matches_target(entry: dict[str, Any], norm_target: str) -> bool:
    norm_entry = _normalize_ref(entry.get("section_or_rule", ""))
    if not norm_entry or not norm_target:
        return False
    if norm_entry == norm_target:
        return True
    # Allow a section-level entry (e.g. "Section 16") to satisfy "Section 16(4)" if "(4)" appears in text
    if norm_target.startswith(norm_entry + "("):
        subclause = norm_target[len(norm_entry) :]
        first_paren = re.match(r"(\([^)]+\))", subclause)
        if first_paren and first_paren.group(1) in (entry.get("text") or "").lower():
            return True
    return False


def index_lookup(
    query: str,
    index_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Looks up Section/Rule entries in the local statute index JSON file."""
    path = index_path or _default_index_path()
    if not path.exists():
        return []

    targets = extract_section_and_rule_refs(query)
    if not targets:
        return []

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"Failed reading statute index at '{path}': {e}")
        return []

    entries = payload.get("entries") or []
    if not isinstance(entries, list) or not entries:
        return []

    query_l = (query or "").lower()
    wants_igst = "igst" in query_l and "cgst" not in query_l
    wants_cgst = "cgst" in query_l and "igst" not in query_l

    matched: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for target in targets:
        norm_target = _normalize_ref(target)
        target_hits = [e for e in entries if _entry_matches_target(e, norm_target)]
        if wants_igst:
            igst_only = [e for e in target_hits if "igst" in (e.get("act") or "").lower()]
            if igst_only:
                target_hits = igst_only
        elif wants_cgst:
            cgst_only = [e for e in target_hits if "cgst" in (e.get("act") or "").lower()]
            if cgst_only:
                target_hits = cgst_only

        for entry in target_hits:
            key = (
                (entry.get("act") or "").strip().lower(),
                _normalize_ref(entry.get("section_or_rule", "")),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            matched.append({**entry, "matched_target": target})

    return matched


def partition_targets_by_index(
    requested_targets: list[str],
    index_hits: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Splits requested Section/Rule targets into (covered_by_index, uncovered_by_index)."""
    covered: list[str] = []
    uncovered: list[str] = []
    for target in requested_targets:
        norm_target = _normalize_ref(target)
        if any(_entry_matches_target(hit, norm_target) for hit in index_hits):
            covered.append(target)
        else:
            uncovered.append(target)
    return covered, uncovered
