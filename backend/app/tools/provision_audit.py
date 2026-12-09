from __future__ import annotations

import re
from typing import Any

# Generic syntax-only legal citation extractors (zero hardcoded section numbers or doctrine)
_SECTION_LIST_RE = re.compile(
    r"(?:\b(?:Sections?|Secs?\.?)\s+|\bu/s\s+|\bs\.\s*)"
    r"(\d+[A-Za-z]?(?:[ \t]*\([0-9a-zA-Z]+\))*"
    r"(?:\s*(?:,|and|or|&)\s*(?:\d+[A-Za-z]?(?:[ \t]*\([0-9a-zA-Z]+\))*)){0,5})",
    re.IGNORECASE,
)
_RULE_LIST_RE = re.compile(
    r"\b(?:Rules?|R\.)\s*"
    r"(\d+[A-Za-z]?(?:[ \t]*\([0-9a-zA-Z]+\))*"
    r"(?:\s*(?:,|and|or|&)\s*(?:\d+[A-Za-z]?(?:[ \t]*\([0-9a-zA-Z]+\))*)){0,5})",
    re.IGNORECASE,
)
_FINANCE_ACT_TRAIL_RE = re.compile(
    r"^\s*(?:of\s+(?:the\s+)?)?Finance(?:\s*\(No\.?\s*\d+\))?\s+Act(?:,?\s*(20\d{2}))?",
    re.IGNORECASE,
)
_NOTIF_RE = re.compile(
    r"\bNotifications?\s*(?:No\.?\s*)?(\d+/\d{4}(?:-[A-Za-z]+(?:\([A-Za-z]+\))?)?)",
    re.IGNORECASE,
)
_CIRC_RE = re.compile(
    r"\bCirculars?\s*(?:No\.?\s*)?(\d+/\d+/\d{4}(?:-[A-Za-z]+)?)",
    re.IGNORECASE,
)
_SINGLE_NUM_REF_RE = re.compile(r"\d+[A-Za-z]?(?:[ \t]*\([0-9a-zA-Z]+\))*")
_ACT_TOKEN_RE = re.compile(r"\b(CGST|IGST|SGST|UTGST)\b", re.IGNORECASE)


def _split_base_and_subclauses(ref: str) -> tuple[str, list[str]]:
    cleaned = re.sub(r"\s+", "", (ref or "").strip())
    m = re.match(r"^(\d+[A-Za-z]?)((?:\([0-9a-zA-Z]+\))*)$", cleaned)
    if not m:
        return cleaned.lower(), []
    base = m.group(1).lower()
    subs = re.findall(r"\(([0-9a-zA-Z]+)\)", m.group(2))
    return base, [s.lower() for s in subs]


def extract_provision_mentions(text: str) -> list[dict[str, str]]:
    """Extracts normalized statutory citation mentions using domain-agnostic syntax patterns."""
    if not text:
        return []

    mentions: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    def _add(kind: str, norm_key: str, display: str) -> None:
        sig = (kind, norm_key.lower())
        if sig in seen_keys:
            return
        seen_keys.add(sig)
        mentions.append({"kind": kind, "key": norm_key.lower(), "display": display})

    for m in _SECTION_LIST_RE.finditer(text):
        trailing = text[m.end() : m.end() + 45]
        fa_match = _FINANCE_ACT_TRAIL_RE.match(trailing)
        year = (fa_match.group(1) or "").strip() if fa_match else ""
        for item in _SINGLE_NUM_REF_RE.findall(m.group(1)):
            item_clean = re.sub(r"\s+", "", item)
            if fa_match:
                key = f"{item_clean}|fa:{year}".lower()
                label = f"Section {item_clean} Finance Act{f' {year}' if year else ''}"
                _add("finance_act_section", key, label)
            else:
                _add("section", item_clean.lower(), f"Section {item_clean}")

    for m in _RULE_LIST_RE.finditer(text):
        for item in _SINGLE_NUM_REF_RE.findall(m.group(1)):
            item_clean = re.sub(r"\s+", "", item)
            _add("rule", item_clean.lower(), f"Rule {item_clean}")

    for m in _NOTIF_RE.finditer(text):
        raw_full = m.group(1).strip()
        num_year = re.match(r"^(\d+/\d{4})", raw_full)
        if num_year:
            _add("notification", num_year.group(1), f"Notification No. {raw_full}")

    for m in _CIRC_RE.finditer(text):
        raw_full = m.group(1).strip()
        num_year = re.match(r"^(\d+/\d+/\d{4})", raw_full)
        if num_year:
            _add("circular", num_year.group(1), f"Circular No. {raw_full}")

    return mentions


def _record_blob(record: dict[str, Any]) -> str:
    return "\n".join(
        part for part in (
            str(record.get("title") or ""),
            str(record.get("section_or_rule") or ""),
            str(record.get("excerpt") or ""),
        )
        if part
    )


def _has_bare_base(prefix_kind: str, base: str, blob: str) -> bool:
    base_esc = re.escape(base)
    if prefix_kind == "section":
        if re.search(
            rf"(?:\b(?:Sections?|Secs?\.?)\s*|\bu/s\s*|\bs\.\s*){base_esc}(?!\d|[A-Za-z])",
            blob,
            re.IGNORECASE,
        ):
            return True
        if re.search(rf"(?:^|\n)\s*{base_esc}\.\s+[A-Za-z]", blob):
            return True
        return False

    if re.search(rf"\b(?:Rules?|R\.)\s*{base_esc}(?!\d|[A-Za-z])", blob, re.IGNORECASE):
        return True
    if re.search(rf"(?:^|\n)\s*{base_esc}\.\s+[A-Za-z]", blob):
        return True
    return False


def is_provision_in_record(mention: dict[str, str], record: dict[str, Any]) -> bool:
    """Checks at exact sub-clause granularity whether a single retrieved record supports a provision."""
    blob = _record_blob(record)
    if not blob.strip():
        return False

    kind = mention["kind"]
    key = mention["key"]

    if kind == "notification":
        return bool(re.search(rf"(?<!\d){re.escape(key)}(?!\d)", blob))

    if kind == "circular":
        return bool(re.search(rf"(?<!\d){re.escape(key)}(?!\d)", blob))

    if kind == "finance_act_section":
        ref_part, _, fa_part = key.partition("|fa:")
        base, subs = _split_base_and_subclauses(ref_part)
        if "finance" not in blob.lower() or "act" not in blob.lower():
            return False
        if fa_part and fa_part not in blob:
            return False
        spaced_ref = re.sub(r"\\\(", r"[ \\t]*\\(", re.escape(ref_part))
        exact_pat = rf"(?:\b(?:Sections?|Secs?\.?)\s*|\bu/s\s*|\bs\.\s*){spaced_ref}(?![0-9A-Za-z(])"
        if re.search(exact_pat, blob, re.IGNORECASE):
            return True
        return bool(subs and _has_bare_base("section", base, blob) and all(
            re.search(rf"(?:^|\n|\bsub-?section\s*)\({re.escape(s)}\)", blob, re.IGNORECASE) for s in subs
        ))

    if kind in ("section", "rule"):
        base, subs = _split_base_and_subclauses(key)
        prefix_pat = (
            r"(?:\b(?:Sections?|Secs?\.?)\s*|\bu/s\s*|\bs\.\s*)"
            if kind == "section"
            else r"\b(?:Rules?|R\.)\s*"
        )
        # Allow match when exact number appears with optional whitespace before '(' OR inside a plural list
        spaced_ref = re.sub(r"\\\(", r"[ \\t]*\\(", re.escape(key))
        if re.search(rf"{prefix_pat}{spaced_ref}(?![0-9A-Za-z(])", blob, re.IGNORECASE):
            return True

        # Check plural list mentions directly extracted from the record
        record_keys = {m["key"] for m in extract_provision_mentions(blob) if m["kind"] == kind}
        if key in record_keys:
            return True
        # Parent clause satisfies exact prefix match if record carries deeper sub-clause (e.g. record has 17(5)(a), draft cites 17(5))
        if not subs and any(_split_base_and_subclauses(rk)[0] == base for rk in record_keys):
            return True
        if subs and any(
            rk.startswith(f"{key}(") for rk in record_keys
        ):
            return True

        # Bare-act co-occurrence inside the SAME record only (e.g., heading "16. ..." + line-start "(5) Notwithstanding")
        if subs and _has_bare_base(kind, base, blob):
            clause_noun = r"sub-?sections?|clauses?|provisos?" if kind == "section" else r"sub-?rules?|clauses?|provisos?"
            for idx, sub in enumerate(subs):
                if idx == 0:
                    has_sub = bool(
                        re.search(
                            rf'(?:^|\n)\s*\({re.escape(sub)}\)\s+[A-Z("]'
                            rf"|\b(?:{clause_noun})\s*\({re.escape(sub)}\)"
                            rf"|(?<!\w){re.escape(base)}[ \t]*\({re.escape(sub)}\)",
                            blob,
                            re.IGNORECASE,
                        )
                    )
                else:
                    has_sub = bool(
                        re.search(
                            rf'(?:^|\n)\s*\({re.escape(sub)}\)\s+[A-Za-z("]'
                            rf"|\b(?:clauses?|sub-clauses?)\s*\({re.escape(sub)}\)"
                            rf"|{re.escape(base)}[ \t]*\({re.escape(subs[0])}\)[ \t]*\({re.escape(sub)}\)",
                            blob,
                            re.IGNORECASE,
                        )
                    )
                if not has_sub:
                    return False
            return True

        if not subs:
            return _has_bare_base(kind, base, blob)

    return False


def extract_allowed_provisions(evidence_records: list[dict[str, Any]], limit: int = 24) -> list[str]:
    """Builds a deduplicated allowlist of provisions present in retrieved evidence records."""
    if not evidence_records:
        return []

    displays: list[str] = []
    seen: set[str] = set()
    for rec in evidence_records:
        blob = _record_blob(rec)
        for m in extract_provision_mentions(blob):
            sig = f"{m['kind']}:{m['key']}"
            if sig not in seen:
                seen.add(sig)
                displays.append(m["display"])
                if len(displays) >= limit:
                    return displays

        # Also promote bare-act line sub-sections (e.g. Section 16 heading + '\n(5) Notwithstanding...')
        sec_title = re.search(r"^\s*(Section|Rule)\s+(\d+[A-Za-z]?)\b", str(rec.get("title") or ""), re.IGNORECASE)
        if sec_title:
            kind_w = sec_title.group(1).capitalize()
            base_n = sec_title.group(2)
            for sub_m in re.finditer(r'(?:^|\n)\s*\((\d+[a-z]?)\)\s+[A-Z("]', str(rec.get("excerpt") or "")):
                sub_val = sub_m.group(1)
                sig = f"{kind_w.lower()}:{base_n.lower()}({sub_val.lower()})"
                if sig not in seen:
                    seen.add(sig)
                    displays.append(f"{kind_w} {base_n}({sub_val})")
                    if len(displays) >= limit:
                        return displays
    return displays


def find_unretrieved_provisions(
    text: str,
    evidence_records: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Returns statutory citations present in text that are unsupported by any retrieved record."""
    if not text or not evidence_records:
        return extract_provision_mentions(text) if not evidence_records else []

    mentions = extract_provision_mentions(text)
    unretrieved: list[dict[str, str]] = []
    for mention in mentions:
        if not any(is_provision_in_record(mention, rec) for rec in evidence_records):
            unretrieved.append(mention)
    return unretrieved


def anchor_matches_record(label: str, record: dict[str, Any]) -> bool:
    """Checks whether an anchor label's Act/provision claims are actually supported by that record."""
    clean_label = (label or "").strip()
    if not clean_label or re.match(r"^SRC-\d{3}$", clean_label, re.IGNORECASE):
        return True

    blob = _record_blob(record)
    blob_l = blob.lower()

    label_acts = {a.upper() for a in _ACT_TOKEN_RE.findall(clean_label)}
    if label_acts:
        record_acts = {a.upper() for a in _ACT_TOKEN_RE.findall(blob)}
        if record_acts and not (label_acts & record_acts):
            return False
        if not record_acts and not all(act.lower() in blob_l for act in label_acts):
            return False

    label_mentions = extract_provision_mentions(clean_label)
    for mention in label_mentions:
        if not is_provision_in_record(mention, record):
            return False

    return True
