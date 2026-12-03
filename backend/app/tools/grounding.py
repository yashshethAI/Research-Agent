from __future__ import annotations

import re
from typing import Any

_SRC_ID_RE = re.compile(r"SRC-\d{3}", re.IGNORECASE)

_MONTHS = (
    r"january|february|march|april|may|june|july|august|"
    r"september|october|november|december"
)

_DATE_PATTERNS = (
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS}),?\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(rf"\b(?:{_MONTHS})\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b"),
)
_PERCENT_RE = re.compile(
    r"\b\d+(?:,\d+)*(?:\.\d+)?(?:%|\s*(?:per\s+cent|percent)\b)",
    re.IGNORECASE,
)
_AMOUNT_PATTERNS = (
    re.compile(
        r"(?:₹|rs\.?|inr)\s*\d+(?:,\d+)*(?:\.\d+)?(?:\s*(?:lakh|lakhs|crore|crores|thousand))?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d+(?:,\d+)*(?:\.\d+)?\s*(?:lakh|lakhs|crore|crores)\b", re.IGNORECASE),
    re.compile(r"\b\d{1,3}(?:,\d{2,3})+\b"),
)
_SECTION_RULE_RE = re.compile(
    r"\b(?:Section|Sec\.?|Rule|R\.)\s*\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*",
    re.IGNORECASE,
)


def normalize_for_grounding(text: str) -> str:
    """Normalizes commas, currency symbols, percentages, ordinals, and section prefixes."""
    s = (text or "").lower()
    # Strip commas between digits and trailing commas after month/day
    s = re.sub(r"(?<=\d),(?=\d)", "", s)
    s = s.replace(",", " ")
    # Normalize currency symbols/prefixes away so ₹5 crore, Rs. 5 crore, and 5 crore match
    s = re.sub(r"₹|\brs\.?(?=\s*\d)|\binr(?=\s*\d)", " ", s)
    # Normalize "per cent" / "percent" to "%"
    s = re.sub(r"\s*(?:per\s+cent|percent)\b", "%", s)
    s = re.sub(r"\s+%", "%", s)
    # Normalize plural Indian units
    s = re.sub(r"\blakhs\b", "lakh", s)
    s = re.sub(r"\bcrores\b", "crore", s)
    # Strip ordinal day suffixes (30th -> 30, 1st -> 1)
    s = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", s)
    # Normalize section/rule abbreviations and remove spaces before subclause parentheses
    s = re.sub(r"\bsec\.?\s*", "section ", s)
    s = re.sub(r"\br\.\s*", "rule ", s)
    s = re.sub(r"\b(section|rule)\s+(\d+[a-z]?)\s*\(", r"\1 \2(", s)
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_tokens_by_category(text: str) -> tuple[list[str], list[str]]:
    """Returns (numeric_or_date_tokens, section_or_rule_tokens) without span overlap."""
    raw = text or ""
    occupied: list[tuple[int, int]] = []
    numeric_date_tokens: list[str] = []
    section_rule_tokens: list[str] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= a or start >= b) for a, b in occupied)

    def _collect(pattern: re.Pattern[str], bucket: list[str]) -> None:
        for m in pattern.finditer(raw):
            start, end = m.span()
            if _overlaps(start, end):
                continue
            token = m.group(0).strip()
            if token:
                occupied.append((start, end))
                bucket.append(token)

    for pat in _DATE_PATTERNS:
        _collect(pat, numeric_date_tokens)
    _collect(_PERCENT_RE, numeric_date_tokens)
    for pat in _AMOUNT_PATTERNS:
        _collect(pat, numeric_date_tokens)
    _collect(_SECTION_RULE_RE, section_rule_tokens)

    return numeric_date_tokens, section_rule_tokens


def extract_groundable_tokens(bullet: str) -> list[str]:
    """Extracts amounts, percentages, dates, and Section/Rule references from a bullet."""
    numeric_dates, sections = _extract_tokens_by_category(bullet)
    return [*numeric_dates, *sections]


def _token_in_normalized_corpus(norm_token: str, norm_corpus: str) -> bool:
    if not norm_token:
        return True
    if not norm_corpus:
        return False

    escaped = re.escape(norm_token)
    if re.search(rf"(?<![\da-z]){escaped}(?![\da-z%])", norm_corpus):
        return True

    # Support split CBIC bare-act heading + subclause, e.g. 'section 16 ... (4)'
    sub_match = re.match(r"^((?:section|rule)\s+\d+[a-z]?)\((\d+[a-z]?)\)", norm_token)
    if sub_match:
        base, sub = sub_match.group(1), f"({sub_match.group(2)})"
        if re.search(rf"(?<![\da-z]){re.escape(base)}(?![\da-z])", norm_corpus) and sub in norm_corpus:
            return True

    return False


def ungrounded_tokens(bullet: str, cited_excerpts: list[str] | str) -> list[str]:
    """Returns extracted tokens from bullet that do not appear in cited_excerpts."""
    tokens = extract_groundable_tokens(bullet)
    if not tokens:
        return []

    if isinstance(cited_excerpts, str):
        corpus_raw = cited_excerpts
    else:
        corpus_raw = "\n".join(ex for ex in cited_excerpts if ex)
    norm_corpus = normalize_for_grounding(corpus_raw)

    missing: list[str] = []
    seen_norm: set[str] = set()
    for tok in tokens:
        norm_tok = normalize_for_grounding(tok)
        if not norm_tok or norm_tok in seen_norm:
            continue
        seen_norm.add(norm_tok)
        if not _token_in_normalized_corpus(norm_tok, norm_corpus):
            missing.append(tok)
    return missing


def check_bullets_grounding(
    text: str,
    evidence_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Checks each bullet line in text against the excerpts of the SRC-XXX IDs it cites."""
    findings: list[dict[str, Any]] = []
    for raw_line in (text or "").splitlines():
        stripped = raw_line.strip()
        if not (stripped.startswith("- ") or stripped.startswith("* ")):
            continue
        src_ids = list(dict.fromkeys(m.upper() for m in _SRC_ID_RE.findall(stripped)))
        cited_excerpts = [
            (evidence_by_id.get(sid) or {}).get("excerpt", "")
            for sid in src_ids
            if sid in evidence_by_id
        ]
        bad = ungrounded_tokens(stripped, cited_excerpts)
        if bad:
            findings.append({
                "bullet": stripped,
                "src_ids": src_ids,
                "ungrounded": bad,
            })
    return findings


def has_ungrounded_figure_or_date(
    text: str,
    evidence_records: list[dict[str, Any]],
) -> bool:
    """Returns True if any numeric amount, percentage, or date in text is absent from its cited excerpts."""
    by_id: dict[str, dict[str, Any]] = {
        (e.get("source_id") or "").upper(): e
        for e in evidence_records
        if e.get("source_id")
    }
    all_excerpts = [e.get("excerpt") or "" for e in evidence_records]

    bullet_lines = [
        ln.strip()
        for ln in (text or "").splitlines()
        if ln.strip().startswith("- ") or ln.strip().startswith("* ")
    ]
    lines_to_check = bullet_lines if bullet_lines else ([text] if (text or "").strip() else [])

    for line in lines_to_check:
        numeric_dates, _ = _extract_tokens_by_category(line)
        if not numeric_dates:
            continue
        src_ids = list(dict.fromkeys(m.upper() for m in _SRC_ID_RE.findall(line)))
        cited_excerpts = (
            [(by_id.get(sid) or {}).get("excerpt", "") for sid in src_ids if sid in by_id]
            if src_ids
            else all_excerpts
        )
        norm_corpus = normalize_for_grounding("\n".join(ex for ex in cited_excerpts if ex))
        for tok in numeric_dates:
            norm_tok = normalize_for_grounding(tok)
            if norm_tok and not _token_in_normalized_corpus(norm_tok, norm_corpus):
                return True
    return False
