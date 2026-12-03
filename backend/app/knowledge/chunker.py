from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from backend.app.core.config import settings

_SECTION_HEADING_RE = re.compile(
    r"(?m)^(?:\*{0,2}\s*(?:#{1,4}\s*)?)"
    r"((?:Section|Sec\.?|Rule)\s+\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)"
    r"\s*[-–:.]?\s*([^\n]*)$",
    re.IGNORECASE,
)
_CLAUSE_START_RE = re.compile(
    r"(?m)^\s*(?:\(\d+[a-zA-Z]?\)|\([a-z]{1,3}\)|Provided\s+(?:also\s+|further\s+)?that\b|Explanation\s*[.—:-])"
)
_FOOTNOTE_RE = re.compile(
    r"(?m)^\s*(\d+)\.\s+(Inserted|Substituted|Omitted|Renumbered)\b([^\n]+(?:\n(?!\s*\d+\.\s+(?:Inserted|Substituted|Omitted|Renumbered)\b)[^\n]+)*)",
    re.IGNORECASE,
)
_WEF_DATE_RE = re.compile(
    r"w\.e\.f\.?\s*(\d{1,2}[-./]\d{1,2}[-./]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+\d{4})",
    re.IGNORECASE,
)
_FOR_OLD_TEXT_RE = re.compile(r"""\bfor\s+['"“](.+?)['"”](?:\s|$|\.)""", re.IGNORECASE | re.DOTALL)
_CIRCULAR_NO_RE = re.compile(r"Circular\s+No\.?\s*([\d/]+(?:-GST)?)", re.IGNORECASE)
_NOTIF_NO_RE = re.compile(r"Notification\s+No\.?\s*(\d+/\d{4}(?:[-\s]*[A-Za-z()]+)*)", re.IGNORECASE)
_SEC_REF_RE = re.compile(r"\b(?:Section|Sec\.?)\s+(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)", re.IGNORECASE)
_RULE_REF_RE = re.compile(r"\bRule\s+(\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*)", re.IGNORECASE)

_CASE_SECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("headnote", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:head\s*note|headnote|summary|held\s+in\s+brief)\b")),
    ("facts", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:facts(?:\s+of\s+the\s+case)?|brief\s+facts|background)\b")),
    ("petitioner_arg", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:submissions?\s+(?:of|for)\s+(?:the\s+)?petitioner|petitioner(?:'s)?\s+contention|learned\s+counsel\s+for\s+(?:the\s+)?petitioner)\b")),
    ("respondent_arg", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:submissions?\s+(?:of|for)\s+(?:the\s+)?respondent|revenue(?:'s)?\s+contention|departmental\s+representative)\b")),
    ("analysis", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:discussions?\s+and\s+findings|observations?|statutory\s+analysis|consideration)\b")),
    ("held", re.compile(r"(?im)^\s*(?:#{1,4}\s*)?(?:held|order|conclusion|decision|operative\s+part|ratio\s+decidendi)\b")),
)


@dataclass
class LegalParentUnit:
    parent_id: str
    doc_id: str
    unit_index: int
    section_or_rule: str
    heading: str
    full_content: str
    effective_date_note: str = ""
    valid_from: date | None = None
    valid_to: date | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LegalChunk:
    chunk_id: str
    doc_id: str
    parent_id: str
    chunk_index: int
    section_or_rule: str
    chunk_role: str
    content: str
    retrieval_text: str
    valid_from: date | None = None
    valid_to: date | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedLink:
    source_entity: str
    relation_type: str
    target_entity: str
    notes: str = ""


@dataclass
class ChunkedDocument:
    archetype: str
    parents: list[LegalParentUnit]
    chunks: list[LegalChunk]
    links: list[ExtractedLink]


def parse_indian_date(raw: str | None) -> date | None:
    if not raw:
        return None
    cleaned = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", raw.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.replace(",", "")
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def detect_document_archetype(
    title: str,
    text: str,
    tables: list[list[list[str]]] | None = None,
    doc_type_hint: str | None = None,
) -> str:
    """Detects which of the 5 GST document archetypes governs chunking."""
    hint = (doc_type_hint or "").lower()
    if hint in ("rate_notification", "amending_notification", "circular", "case_law", "bare_act"):
        return hint

    head = f"{title}\n{text[:2500]}".lower()
    if any(k in head for k in ("high court", "supreme court", "gstat", "cestat", "writ petition", "coram", "advance ruling")):
        return "case_law"
    if "circular" in (title or "").lower() or re.match(r"^\s*(?:cbic\s+)?circular\s+no\.?", (text or "").strip()[:300], re.IGNORECASE):
        return "circular"
    if any(k in head for k in ("hereby makes the following rules further to amend", "further to amend the notification", "shall be substituted", "shall be omitted")) and "notification" in head:
        return "amending_notification"
    if tables:
        for tbl in tables[:3]:
            header_line = " ".join(tbl[0]).lower() if tbl else ""
            if any(col in header_line for col in ("hsn", "sac", "rate", "cgst", "tariff", "heading", "condition")):
                return "rate_notification"
    if "notification" in head and any(k in head for k in ("table", "rate of central tax", "exempts the intra-state")):
        return "rate_notification"
    return "bare_act"


def _split_text_window(text: str, max_chars: int = 750) -> list[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]
    paras = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    out: list[str] = []
    buf = ""
    for para in paras:
        if len(para) > max_chars:
            if buf:
                out.append(buf.strip())
                buf = ""
            sentences = re.split(r"(?<=[.!?])\s+", para)
            s_buf = ""
            for sent in sentences:
                if s_buf and len(s_buf) + len(sent) + 1 > max_chars:
                    out.append(s_buf.strip())
                    s_buf = sent
                else:
                    s_buf = f"{s_buf} {sent}".strip() if s_buf else sent
            if s_buf:
                out.append(s_buf.strip())
        elif buf and len(buf) + len(para) + 2 > max_chars:
            out.append(buf.strip())
            buf = para
        else:
            buf = f"{buf}\n\n{para}".strip() if buf else para
    if buf:
        out.append(buf.strip())
    return out


def _extract_cross_links(source_entity: str, text: str, relation_default: str = "REFERENCES") -> list[ExtractedLink]:
    links: list[ExtractedLink] = []
    seen: set[tuple[str, str, str]] = set()
    for n in _NOTIF_NO_RE.findall(text):
        target = f"Notification No. {n.strip()}"
        key = (source_entity, "MODIFIES_OR_CITES", target)
        if key not in seen and target.lower() != source_entity.lower():
            seen.add(key)
            links.append(ExtractedLink(source_entity, "MODIFIES_OR_CITES", target))
    for c in _CIRCULAR_NO_RE.findall(text):
        target = f"Circular No. {c.strip()}"
        key = (source_entity, "CLARIFIES", target)
        if key not in seen and target.lower() != source_entity.lower():
            seen.add(key)
            links.append(ExtractedLink(source_entity, "CLARIFIES", target))
    for s in _SEC_REF_RE.findall(text):
        target = f"Section {s.strip()}"
        key = (source_entity, relation_default, target)
        if key not in seen and target.lower() != source_entity.lower():
            seen.add(key)
            links.append(ExtractedLink(source_entity, relation_default, target))
    for r in _RULE_REF_RE.findall(text):
        target = f"Rule {r.strip()}"
        key = (source_entity, relation_default, target)
        if key not in seen and target.lower() != source_entity.lower():
            seen.add(key)
            links.append(ExtractedLink(source_entity, relation_default, target))
    return links


def _chunk_bare_act(doc_id: str, title: str, text: str, max_parent_chars: int) -> ChunkedDocument:
    matches = list(_SECTION_HEADING_RE.finditer(text))
    sections: list[tuple[str, str, str]] = []
    if matches:
        for idx, m in enumerate(matches):
            start = m.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            sec_label = re.sub(r"\s+", " ", m.group(1)).strip()
            heading = (m.group(2) or "").strip()
            body = text[start:end].strip()
            sections.append((sec_label, heading, body))
    else:
        sections.append((title[:80] or "Statutory Provision", title, text.strip()))

    parents: list[LegalParentUnit] = []
    chunks: list[LegalChunk] = []
    links: list[ExtractedLink] = []
    chunk_counter = 0

    for unit_idx, (sec_label, heading, full_body) in enumerate(sections):
        # Separate CBIC amendment footnotes while capturing effective dates
        footnotes: list[dict[str, Any]] = []
        body_no_footnotes = full_body
        for fm in _FOOTNOTE_RE.finditer(full_body):
            raw_fn = fm.group(0).strip()
            wef_m = _WEF_DATE_RE.search(raw_fn)
            wef_str = wef_m.group(1) if wef_m else ""
            wef_date = parse_indian_date(wef_str)
            old_m = _FOR_OLD_TEXT_RE.search(raw_fn)
            footnotes.append({
                "marker": fm.group(1),
                "action": fm.group(2),
                "raw": raw_fn,
                "wef_date": wef_date,
                "wef_str": wef_str,
                "prior_text": old_m.group(1).strip() if old_m else "",
            })
        if footnotes:
            body_no_footnotes = _FOOTNOTE_RE.sub("", full_body).strip()

        eff_notes = [f"{fn['action']} w.e.f. {fn['wef_str']}" for fn in footnotes if fn["wef_str"]]
        eff_summary = "; ".join(eff_notes[:4])
        latest_wef = max((fn["wef_date"] for fn in footnotes if fn["wef_date"]), default=None)

        parent_blocks = _split_text_window(body_no_footnotes, max_chars=max_parent_chars)
        for part_i, parent_body in enumerate(parent_blocks or [body_no_footnotes]):
            parent_id = str(uuid.uuid4())
            parent_display = f"{parent_body}\n[Effective History: {eff_summary}]" if eff_summary else parent_body
            parents.append(
                LegalParentUnit(
                    parent_id=parent_id,
                    doc_id=doc_id,
                    unit_index=len(parents),
                    section_or_rule=sec_label,
                    heading=heading,
                    full_content=parent_display[: max_parent_chars + 400],
                    effective_date_note=eff_summary,
                    valid_from=latest_wef,
                    metadata={"part": part_i + 1, "title": title},
                )
            )

            # Determine governing stem (text before first sub-clause/proviso) to prevent orphan clauses
            clause_matches = list(_CLAUSE_START_RE.finditer(parent_body))
            stem = parent_body[: clause_matches[0].start()].strip() if clause_matches else ""
            stem_preview = re.sub(r"\s+", " ", stem)[:240]

            breadcrumb = f"[{title} | {sec_label}" + (f" ({heading})" if heading else "")
            if eff_summary:
                breadcrumb += f" | {eff_summary}"
            breadcrumb += "]"

            has_proviso_or_expl = bool(re.search(r"\b(?:provided\s+(?:also\s+|further\s+)?that|explanation)\b", parent_body, re.IGNORECASE))
            if clause_matches and (len(parent_body) > 400 or has_proviso_or_expl):
                segments: list[tuple[str, str]] = []
                if stem:
                    segments.append(("operative", stem))
                for cm_idx, cm in enumerate(clause_matches):
                    c_start = cm.start()
                    c_end = clause_matches[cm_idx + 1].start() if cm_idx + 1 < len(clause_matches) else len(parent_body)
                    seg_text = parent_body[c_start:c_end].strip()
                    seg_lower = seg_text.lower()
                    role = (
                        "proviso"
                        if seg_lower.startswith("provided")
                        else "explanation"
                        if seg_lower.startswith("explanation")
                        else "operative"
                    )
                    segments.append((role, seg_text))
            else:
                segments = [("operative", w) for w in _split_text_window(parent_body, max_chars=750)]

            for role, seg_text in segments:
                for sub_w in _split_text_window(seg_text, max_chars=750):
                    stem_ctx = f" Stem: {stem_preview}" if stem_preview and stem_preview not in sub_w else ""
                    retrieval_text = f"{breadcrumb}{stem_ctx}\n{sub_w}".strip()
                    chunks.append(
                        LegalChunk(
                            chunk_id=str(uuid.uuid4()),
                            doc_id=doc_id,
                            parent_id=parent_id,
                            chunk_index=chunk_counter,
                            section_or_rule=sec_label,
                            chunk_role=role,
                            valid_from=latest_wef,
                            content=sub_w,
                            retrieval_text=retrieval_text,
                            metadata={"archetype": "bare_act"},
                        )
                    )
                    chunk_counter += 1

        # Store historical superseded text in dedicated date-bounded chunks (filtered out by default!)
        if footnotes and parents:
            target_parent_id = parents[-1].parent_id
            for fn in footnotes:
                hist_text = (
                    f"[Historical Pre-Amendment Wording | {title} | {sec_label} | Superseded w.e.f. {fn['wef_str'] or 'amendment'}]\n"
                    f"{fn['raw']}"
                )
                chunks.append(
                    LegalChunk(
                        chunk_id=str(uuid.uuid4()),
                        doc_id=doc_id,
                        parent_id=target_parent_id,
                        chunk_index=chunk_counter,
                        section_or_rule=sec_label,
                        chunk_role="historical_version",
                        valid_to=fn["wef_date"],
                        content=fn["raw"],
                        retrieval_text=hist_text,
                        metadata={"prior_text": fn["prior_text"], "archetype": "bare_act"},
                    )
                )
                chunk_counter += 1

        links.extend(_extract_cross_links(sec_label, body_no_footnotes))

    return ChunkedDocument("bare_act", parents, chunks, links)


def _looks_like_header_row(row: list[str], first_header: list[str]) -> bool:
    return [c.lower() for c in row] == [c.lower() for c in first_header]


def _chunk_rate_table(
    doc_id: str,
    title: str,
    text: str,
    tables: list[list[list[str]]],
    max_parent_chars: int,
) -> ChunkedDocument:
    if not tables:
        return _chunk_bare_act(doc_id, title, text, max_parent_chars)

    parents: list[LegalParentUnit] = []
    chunks: list[LegalChunk] = []
    links: list[ExtractedLink] = []
    chunk_counter = 0

    # Carry forward table headers across multi-page rate schedules
    global_header: list[str] | None = None
    merged_rows: list[tuple[list[str], list[str]]] = []
    for tbl in tables:
        if not tbl:
            continue
        first = tbl[0]
        if global_header is None:
            global_header = first
            data_rows = tbl[1:]
        elif _looks_like_header_row(first, global_header) or (len(first) == len(global_header) and any(k in " ".join(first).lower() for k in ("sl.", "hsn", "description", "rate"))):
            global_header = first
            data_rows = tbl[1:]
        else:
            data_rows = tbl
        for row in data_rows:
            merged_rows.append((global_header, row))

    batch_size = 12
    for b_idx in range(0, max(1, len(merged_rows)), batch_size):
        batch = merged_rows[b_idx : b_idx + batch_size]
        if not batch:
            continue
        parent_id = str(uuid.uuid4())
        formatted_rows: list[str] = []
        for hdr, row in batch:
            pairs = [
                f"{hdr[i] if i < len(hdr) and hdr[i] else f'Col{i+1}'}: {val}"
                for i, val in enumerate(row)
                if val
            ]
            formatted_rows.append(" | ".join(pairs))

        parent_body = f"[{title} - Schedule Rows {b_idx + 1}..{b_idx + len(batch)}]\n" + "\n".join(formatted_rows)
        parents.append(
            LegalParentUnit(
                parent_id=parent_id,
                doc_id=doc_id,
                unit_index=len(parents),
                section_or_rule=title[:120],
                heading=f"Schedule Rows {b_idx + 1}-{b_idx + len(batch)}",
                full_content=parent_body[: max_parent_chars + 400],
                metadata={"archetype": "rate_notification"},
            )
        )
        for row_text in formatted_rows:
            retrieval_text = f"[GST Rate/Exemption Schedule | {title}]\n{row_text}"
            chunks.append(
                LegalChunk(
                    chunk_id=str(uuid.uuid4()),
                    doc_id=doc_id,
                    parent_id=parent_id,
                    chunk_index=chunk_counter,
                    section_or_rule=title[:120],
                    chunk_role="table_row",
                    content=row_text,
                    retrieval_text=retrieval_text,
                    metadata={"archetype": "rate_notification"},
                )
            )
            chunk_counter += 1

    # Also keep preamble/explanation text outside tables
    if text.strip():
        preamble_doc = _chunk_bare_act(doc_id, title, text[:6000], max_parent_chars)
        for p in preamble_doc.parents:
            p.unit_index = len(parents)
            parents.append(p)
        for c in preamble_doc.chunks:
            c.chunk_index = chunk_counter
            chunk_counter += 1
            chunks.append(c)
        links.extend(preamble_doc.links)

    return ChunkedDocument("rate_notification", parents, chunks, links)


def _chunk_circular(
    doc_id: str,
    title: str,
    text: str,
    tables: list[list[list[str]]],
    max_parent_chars: int,
) -> ChunkedDocument:
    circ_m = _CIRCULAR_NO_RE.search(f"{title}\n{text[:1500]}")
    circ_label = f"Circular No. {circ_m.group(1)}" if circ_m else title[:100]

    parents: list[LegalParentUnit] = []
    chunks: list[LegalChunk] = []
    links = _extract_cross_links(circ_label, text, relation_default="CLARIFIES")
    chunk_counter = 0

    # Keep Issue + Clarification table rows atomic!
    for tbl in tables or []:
        if len(tbl) < 2:
            continue
        hdr = tbl[0]
        for row in tbl[1:]:
            qa_str = " | ".join(
                f"{hdr[i] if i < len(hdr) and hdr[i] else f'Col{i+1}'}: {val}"
                for i, val in enumerate(row)
                if val
            )
            if not qa_str:
                continue
            parent_id = str(uuid.uuid4())
            full_qa = f"[{circ_label} | {title}]\n{qa_str}"
            parents.append(
                LegalParentUnit(
                    parent_id=parent_id,
                    doc_id=doc_id,
                    unit_index=len(parents),
                    section_or_rule=circ_label,
                    heading="Circular Issue & Clarification",
                    full_content=full_qa[:max_parent_chars],
                    metadata={"archetype": "circular"},
                )
            )
            for win in _split_text_window(qa_str, max_chars=900):
                chunks.append(
                    LegalChunk(
                        chunk_id=str(uuid.uuid4()),
                        doc_id=doc_id,
                        parent_id=parent_id,
                        chunk_index=chunk_counter,
                        section_or_rule=circ_label,
                        chunk_role="circular_qa",
                        content=win,
                        retrieval_text=f"[{circ_label} | {title}]\n{win}",
                        metadata={"archetype": "circular"},
                    )
                )
                chunk_counter += 1

    # Also chunk narrative body paragraphs with circular breadcrumb
    for p_text in _split_text_window(text, max_chars=max_parent_chars):
        parent_id = str(uuid.uuid4())
        parents.append(
            LegalParentUnit(
                parent_id=parent_id,
                doc_id=doc_id,
                unit_index=len(parents),
                section_or_rule=circ_label,
                heading=title,
                full_content=f"[{circ_label}]\n{p_text}"[:max_parent_chars],
                metadata={"archetype": "circular"},
            )
        )
        for win in _split_text_window(p_text, max_chars=750):
            chunks.append(
                LegalChunk(
                    chunk_id=str(uuid.uuid4()),
                    doc_id=doc_id,
                    parent_id=parent_id,
                    chunk_index=chunk_counter,
                    section_or_rule=circ_label,
                    chunk_role="operative",
                    content=win,
                    retrieval_text=f"[{circ_label} | {title}]\n{win}",
                    metadata={"archetype": "circular"},
                )
            )
            chunk_counter += 1

    return ChunkedDocument("circular", parents, chunks, links)


def _chunk_case_law(doc_id: str, title: str, text: str, max_parent_chars: int) -> ChunkedDocument:
    markers: list[tuple[int, str]] = []
    for role, pat in _CASE_SECTION_PATTERNS:
        for m in pat.finditer(text):
            markers.append((m.start(), role))
    markers.sort(key=lambda x: x[0])

    segments: list[tuple[str, str]] = []
    if markers:
        if markers[0][0] > 0:
            segments.append(("facts", text[: markers[0][0]].strip()))
        for idx, (start, role) in enumerate(markers):
            end = markers[idx + 1][0] if idx + 1 < len(markers) else len(text)
            seg = text[start:end].strip()
            if seg:
                segments.append((role, seg))
    else:
        segments.append(("analysis", text.strip()))

    parents: list[LegalParentUnit] = []
    chunks: list[LegalChunk] = []
    links = _extract_cross_links(title[:100], text, relation_default="INTERPRETS")
    chunk_counter = 0

    for role, seg in segments:
        role_banner = (
            "COURT HELD / RATIO DECIDENDI"
            if role in ("held", "headnote")
            else "PETITIONER CONTENTION (ARGUMENTS ONLY - NOT COURT HOLDING)"
            if role == "petitioner_arg"
            else "RESPONDENT / REVENUE CONTENTION (ARGUMENTS ONLY)"
            if role == "respondent_arg"
            else role.upper()
        )
        for p_win in _split_text_window(seg, max_chars=max_parent_chars):
            parent_id = str(uuid.uuid4())
            parents.append(
                LegalParentUnit(
                    parent_id=parent_id,
                    doc_id=doc_id,
                    unit_index=len(parents),
                    section_or_rule=title[:120],
                    heading=role_banner,
                    full_content=f"[{title} | {role_banner}]\n{p_win}"[:max_parent_chars],
                    metadata={"archetype": "case_law", "argument_role": role},
                )
            )
            for c_win in _split_text_window(p_win, max_chars=750):
                chunks.append(
                    LegalChunk(
                        chunk_id=str(uuid.uuid4()),
                        doc_id=doc_id,
                        parent_id=parent_id,
                        chunk_index=chunk_counter,
                        section_or_rule=title[:120],
                        chunk_role=role,
                        content=c_win,
                        retrieval_text=f"[Case Law | {title} | {role_banner}]\n{c_win}",
                        metadata={"archetype": "case_law", "argument_role": role},
                    )
                )
                chunk_counter += 1

    return ChunkedDocument("case_law", parents, chunks, links)


def _chunk_amending_notification(doc_id: str, title: str, text: str, max_parent_chars: int) -> ChunkedDocument:
    notif_m = _NOTIF_NO_RE.search(f"{title}\n{text[:1500]}")
    notif_label = f"Notification No. {notif_m.group(1).strip()}" if notif_m else title[:100]
    preamble = text[:450].strip().replace("\n", " ")

    parents: list[LegalParentUnit] = []
    chunks: list[LegalChunk] = []
    links = _extract_cross_links(notif_label, text, relation_default="MODIFIES")
    chunk_counter = 0

    for p_win in _split_text_window(text, max_chars=max_parent_chars):
        parent_id = str(uuid.uuid4())
        parents.append(
            LegalParentUnit(
                parent_id=parent_id,
                doc_id=doc_id,
                unit_index=len(parents),
                section_or_rule=notif_label,
                heading=title,
                full_content=f"[{notif_label} | {title}]\n{p_win}"[:max_parent_chars],
                metadata={"archetype": "amending_notification"},
            )
        )
        for c_win in _split_text_window(p_win, max_chars=750):
            chunks.append(
                LegalChunk(
                    chunk_id=str(uuid.uuid4()),
                    doc_id=doc_id,
                    parent_id=parent_id,
                    chunk_index=chunk_counter,
                    section_or_rule=notif_label,
                    chunk_role="operative",
                    content=c_win,
                    retrieval_text=f"[Amending Notification: {notif_label} | Preamble: {preamble[:180]}]\n{c_win}",
                    metadata={"archetype": "amending_notification"},
                )
            )
            chunk_counter += 1

    return ChunkedDocument("amending_notification", parents, chunks, links)


def chunk_legal_document(
    doc_id: str,
    title: str,
    text: str,
    tables: list[list[list[str]]] | None = None,
    doc_type_hint: str | None = None,
    max_parent_chars: int | None = None,
) -> ChunkedDocument:
    """Routes a GST document to its archetype-specific Parent-Child chunker."""
    budget = int(max_parent_chars or settings.MAX_PARENT_HYDRATION_CHARS)
    clean_text = (text or "").strip()
    archetype = detect_document_archetype(title, clean_text, tables=tables, doc_type_hint=doc_type_hint)

    if archetype == "rate_notification":
        return _chunk_rate_table(doc_id, title, clean_text, tables or [], budget)
    if archetype == "circular":
        return _chunk_circular(doc_id, title, clean_text, tables or [], budget)
    if archetype == "case_law":
        return _chunk_case_law(doc_id, title, clean_text, budget)
    if archetype == "amending_notification":
        return _chunk_amending_notification(doc_id, title, clean_text, budget)
    return _chunk_bare_act(doc_id, title, clean_text, budget)
