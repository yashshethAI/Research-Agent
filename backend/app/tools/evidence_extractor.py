from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from backend.app.core.config import settings
from backend.app.tools.search.base import SearchResult, sanitize_search_query

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "gst", "has", "have", "how", "if", "in", "into", "is", "it", "its",
    "may", "my", "of", "on", "or", "should", "such", "that", "the", "their", "this",
    "to", "under", "was", "we", "what", "when", "where", "which", "who", "will", "with",
}

_OPERATIVE_CUES = (
    "held that", "clarified", "provided that", "notwithstanding",
    "irrespective of", "w.e.f.", "effective from", "with effect from", "shall come into force",
    "not entitled", "entitled to", "liable to", "exempt from", "reverse charge",
    "time limit", "retrospective", "sub-section", "explanation", "thirtieth day",
)

_PROVISO_CHUNK_RE = re.compile(
    r"\b(?:provided\s+(?:that|further\s+that|also\s+that)|irrespective\s+of|notwithstanding|proviso|unless)\b",
    re.IGNORECASE,
)
_APPLICABILITY_OR_THRESHOLD_QUERY_RE = re.compile(
    r"\b(?:mandatory|required|threshold|limit|cap|exempt|eligible|blocked|below|above|job\s*work|e-?way|inter-?state)\b",
    re.IGNORECASE,
)
_PROVISO_GAP_QUERY_RE = re.compile(
    r"\b(?:job\s*work|inter-?state|e-?way|below|threshold|limit|cap|cancellation|demo\s+vehicle|exempt|exception|proviso)\b",
    re.IGNORECASE,
)
_DATE_OR_AMENDMENT_QUERY_RE = re.compile(
    r"\b(?:effective|w\.e\.f|amendment|notification|self-?invoice|e-?invoic|194q|393|2025|2026|2027|recent|latest|update|november|december|january|april|cancellation)\b",
    re.IGNORECASE,
)
_EFFECTIVE_EVIDENCE_CUE_RE = re.compile(
    r"(?:w\.e\.f\.?|with\s+effect\s+from|effective\s+from|come\s+into\s+force|1(?:st)?\s+(?:january|april|november|december),?\s+202[567]|notification\s+no\.?\s*\d+/202[3-7])",
    re.IGNORECASE,
)

_BOILERPLATE_CUES = (
    "cookie", "privacy policy", "terms of use", "skip to main content",
    "all rights reserved", "subscribe", "advertisement", "advocate for",
)

_SITE_TOKEN_RE = re.compile(r"\bsite:\S+", re.IGNORECASE)
_OR_NOISE_RE = re.compile(r"(?:^\s*(?:OR|AND)\s+|\s+(?:OR|AND)\s*$)", re.IGNORECASE)
_CITATION_RE = re.compile(
    r"(?:Section|Sec\.?|Rule|Notification\s+No\.?|Circular\s+No\.?)\s*[\dA-Za-z()/\-]+",
    re.IGNORECASE,
)
_FOOTNOTE_LINE_RE = re.compile(
    r"(?:^|\n)\s*\d+\.\s+(?:Inserted|Substituted|Omitted|Renumbered)\b",
    re.IGNORECASE,
)
_HISTORICAL_QUERY_RE = re.compile(
    r"\b(?:before\s+amendment|prior\s+to|historical|old\s+provision|erstwhile|history)\b",
    re.IGNORECASE,
)
_CONTINUATION_END_RE = re.compile(
    r"(?:reproduced\s+below|namely\s*[:,-]|following\s*[:,-]|as\s+under)\s*[-:]*$",
    re.IGNORECASE,
)
_THRESHOLD_QUERY_RE = re.compile(
    r"\b(?:crore|lakh|threshold|turnover|limit|rate|exempt(?:ion)?)\b|\b(?:₹|rs\.?)\s*\d+",
    re.IGNORECASE,
)
_DELEGATING_RULE_RE = re.compile(
    r"such\s+class\s+of\s+(?:registered\s+)?persons\s+as\s+may\s+be\s+notified",
    re.IGNORECASE,
)
_CONCRETE_THRESHOLD_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:crore|lakh|%|percent)\b|notification\s+no\.?\s*\d+/\d{4}|thirtieth\s+day\s+of\s+november|30th\s+november)",
    re.IGNORECASE,
)

_GST_SYNONYMS: dict[str, tuple[str, ...]] = {
    "e-invoicing": ("irn", "invoice reference number", "rule 48(4)", "10/2023", "5 crore", "self-invoice", "04/2026", "05/2026", "notification", "threshold", "crore"),
    "einvoicing": ("irn", "invoice reference number", "rule 48(4)", "10/2023", "5 crore", "self-invoice", "04/2026", "05/2026", "notification", "threshold", "crore"),
    "e-invoice": ("irn", "invoice reference number", "rule 48(4)", "10/2023", "5 crore", "self-invoice", "04/2026", "05/2026", "notification", "threshold", "crore"),
    "e-way": ("rule 138", "rule 138(1)", "50,000", "fifty thousand", "job worker", "irrespective", "consignment"),
    "eway": ("rule 138", "rule 138(1)", "50,000", "fifty thousand", "job worker", "irrespective", "consignment"),
    "job": ("job worker", "rule 138(1)", "irrespective", "inter-state", "principal"),
    "itc": ("input", "tax", "credit"),
    "rcm": ("reverse", "charge", "section 49(4)", "section 2(82)", "rule 86", "electronic cash ledger", "circular 172", "self-invoice"),
    "zero-rated": ("export", "sez", "lut", "section 16"),
    "16(4)": ("november", "thirtieth", "16(5)", "16(6)"),
    "cancellation": ("rule 20", "section 29", "reg-16", "05/2026", "08/2026"),
    "discount": ("section 15(3)", "section 34", "commercial credit note", "03/2026"),
    "demo": ("section 17(5)", "further supply", "circular 231", "motor vehicle"),
    "194q": ("section 393", "income-tax act 2025", "50 lakh", "10 crore", "preceding financial year"),
    "393": ("section 194q", "income-tax act 2025", "50 lakh", "10 crore", "preceding financial year"),
    "refund": ("section 54", "rule 89(5)", "1,000", "circular 166", "capital goods", "electronic cash ledger"),
}


def _citation_matches_text(cit: str, text_l: str) -> bool:
    """Matches exact citation or split CBIC heading+subclause (e.g. 'Rule 48 ... (4)')."""
    if cit in text_l:
        return True
    base_match = re.match(r"^([a-z.\s]+\d+[a-z]?)\((\d+[a-z]?)\)", cit)
    if base_match:
        base, sub = base_match.group(1).strip(), f"({base_match.group(2)})"
        return base in text_l and sub in text_l
    return False


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:[().\-/][a-z0-9]+)*", (text or "").lower()) if len(t) > 1]


def _extract_query_keywords(query: str, extra_terms: list[str] | None = None) -> tuple[list[str], list[str]]:
    """Returns (keywords, exact_citation_phrases) extracted from query and plan terms, with GST domain synonyms."""
    combined = f"{query} {' '.join(extra_terms or [])}"
    citations = [c.strip().lower() for c in _CITATION_RE.findall(combined)]
    raw_tokens = _tokenize(combined)
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        for syn_key, syn_vals in _GST_SYNONYMS.items():
            if syn_key in tok:
                for sv in syn_vals:
                    expanded.extend(_tokenize(sv))
    keywords = [t for t in dict.fromkeys(expanded) if t not in _STOPWORDS]
    return keywords, list(dict.fromkeys(citations))


def normalize_llm_search_queries(
    queries: list[str],
    max_queries: int = 4,
    max_words: int = 10,
) -> list[str]:
    """Deterministically cleans LLM-generated queries: strips site: tokens, PII, and excess conversational filler."""
    cleaned_queries: list[str] = []
    for raw in queries:
        if not raw or not isinstance(raw, str):
            continue
        # 1. Strip any site: clauses inserted by small models so SearXNGAdapter controls tier domains
        q = _SITE_TOKEN_RE.sub("", raw)
        q = q.replace("(", " ").replace(")", " ") if "OR" in q else q
        q = _OR_NOISE_RE.sub(" ", q)
        q = re.sub(r"\s+", " ", q).strip(" ,;:-?")

        # 2. Sanitize PII before external transmission
        q = sanitize_search_query(q).strip()
        if not q:
            continue

        # 3. Trim overly long conversational queries while keeping citations/numbers
        words = q.split()
        if len(words) > max_words:
            kept = [w for w in words if w.lower() not in _STOPWORDS or any(c.isdigit() for c in w)]
            words = (kept or words)[:max_words]
            q = " ".join(words)

        if q and q.lower() not in {existing.lower() for existing in cleaned_queries}:
            cleaned_queries.append(q)
        if len(cleaned_queries) >= max_queries:
            break

    return cleaned_queries


_NON_CONTENT_PORTAL_PATHS = (
    "/services/login",
    "/services/searchtp",
    "/gst-number-search",
    "/registration/",
    "/payment/",
    "/help/returns",
    "/login",
    "/signin",
)

_PORTAL_HOMEPAGE_HOSTS = frozenset({
    "gst.gov.in",
    "www.gst.gov.in",
    "services.gst.gov.in",
    "einvoice1.gst.gov.in",
    "cbic.gov.in",
    "www.cbic.gov.in",
    "taxinformation.cbic.gov.in",
})


def is_utility_or_homepage_url(url: str) -> bool:
    """Returns True for generic portal homepages and login/payment/searchtp utility links."""
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    if any(p.rstrip("/") in path for p in _NON_CONTENT_PORTAL_PATHS):
        return True
    if host in _PORTAL_HOMEPAGE_HOSTS and path in ("", "/"):
        return True
    return False

_BOT_BLOCK_MARKERS = (
    "cf-browser-verification",
    "cf-challenge",
    "attention required! | cloudflare",
    "verify you are human",
    "checking your browser before accessing",
    "just a moment...",
    "g-recaptcha",
    "hcaptcha",
    "turnstile",
    "access denied",
    "request blocked",
    "pardon our interruption",
    "enable cookies and javascript",
)


def rerank_search_results(
    results: list[SearchResult],
    query: str,
    target_terms: list[str] | None = None,
) -> list[SearchResult]:
    """Reranks merged search results across queries by source priority, keyword/citation overlap, and URL signal."""
    if not results:
        return []

    keywords, citations = _extract_query_keywords(query, target_terms)
    domain_counts: Counter[str] = Counter()
    scored: list[tuple[float, SearchResult]] = []

    for r in results:
        domain = (r.domain or urlparse(r.url).hostname or "").lower()
        tier, priority, _ = settings.get_domain_authority_info(domain)

        # 1. Authority base score (Tier 1 priority 1 > Tier 1 priority 2 > Tier 2 > Tier 3)
        tier_bonus = 6.0 if tier == "official" else (3.0 if tier == "verified_secondary" else 0.0)
        priority_bonus = max(0.0, 5.0 - float(priority))

        # 2. Query keyword & exact citation overlap in title + snippet
        haystack = f"{r.title} {r.snippet}".lower()
        kw_hits = sum(1 for kw in keywords if kw in haystack)
        cit_hits = sum(1 for cit in citations if cit in haystack)
        overlap_score = (kw_hits * 1.2) + (cit_hits * 3.0)

        # 3. Document quality & bounded recency signal (for current/recent notifications & 2025 Act)
        url_lower = r.url.lower()
        doc_bonus = 0.0
        if url_lower.endswith(".pdf") or any(k in url_lower for k in ("circular", "notification", "judgment", "order", "act")):
            doc_bonus += 2.0
        if any(p in url_lower for p in _NON_CONTENT_PORTAL_PATHS):
            doc_bonus -= 5.0
        if len(url_lower.rstrip("/").split("/")) <= 3 and not r.snippet:
            doc_bonus -= 2.0
        if not _HISTORICAL_QUERY_RE.search(query or ""):
            if re.search(r"\b(?:2025|2026|2027)\b", haystack) and re.search(
                r"\b(?:notification|circular|amendment|w\.e\.f|effective|income-?tax\s+act)\b",
                haystack,
            ):
                doc_bonus += 1.2
            if tier == "official" and re.search(r"\b(?:act|rule|notification|section\s+\d+)\b", haystack):
                doc_bonus += 0.8

        # 4. Upstream search score contribution (bounded)
        upstream = min(max(float(r.score or 0.0), 0.0), 10.0) * 0.25

        # 5. Soft diversity penalty so one domain doesn't monopolize all fetch slots
        domain_counts[domain] += 1
        diversity_penalty = max(0, domain_counts[domain] - 2) * 1.5

        total_score = tier_bonus + priority_bonus + overlap_score + doc_bonus + upstream - diversity_penalty
        scored.append((total_score, r))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored]


_GENERIC_QUERY_WORDS = _STOPWORDS | {
    "latest", "recent", "update", "updates", "amendment", "amendments", "new",
    "current", "rule", "rules", "section", "act", "cgst", "igst", "sgst", "utgst",
    "india", "indian", "law", "position", "legal", "scheme", "2017", "2024", "2025", "2026",
}

_PORTAL_CHROME_RE = re.compile(
    r"(?:skip to main content|screen reader|light theme|dark theme|useful links|"
    r"contact gst council|page last updated on|all rights reserved|###\s*(?:archives|rti|faqs|useful links))",
    re.IGNORECASE,
)


def _strip_portal_chrome(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    kept = [
        ln for ln in lines
        if not _PORTAL_CHROME_RE.search(ln)
        and not re.match(r"^(?:english|hindi|rti|faqs|address\s*:|phone\s*:|e-?mail\s*:)", ln, re.IGNORECASE)
    ]
    return "\n".join(kept).strip()


def detect_bot_block(html_text: str, extracted_text: str) -> bool:
    """Detects WAF, Cloudflare, or CAPTCHA interstitial pages lacking substantive legal text."""
    clean_body = _strip_portal_chrome(extracted_text or "")
    body_l = clean_body.lower()
    if len(clean_body) >= 1200 or any(
        cue in body_l for cue in ("cgst act", "igst act", "notification no", "circular no")
    ):
        return False

    combined_l = f"{(html_text or '')[:12000]}\n{body_l}".lower()
    return any(marker in combined_l for marker in _BOT_BLOCK_MARKERS)


_SOFT_404_MARKERS = (
    "page not found",
    "404 not found",
    "error 404",
    "404 - file or directory not found",
    "the page you are looking for cannot be found",
    "this page could not be found",
)


def detect_error_or_404_page(title: str, extracted_text: str) -> bool:
    """Detects soft-404 / Page Not Found responses that returned HTTP 200 without substantive legal text."""
    title_l = (title or "").strip().lower()
    clean_body = _strip_portal_chrome(extracted_text or "")
    body_l = clean_body.lower()
    if any(m in title_l for m in _SOFT_404_MARKERS):
        return True
    if len(clean_body) < 1200 and any(m in body_l for m in _SOFT_404_MARKERS):
        return True
    return False


def detect_spa_shell(html_text: str, extracted_text: str) -> bool:
    """Detects JS-rendered SPA shells or boilerplate-only portal pages lacking substantive content."""
    clean_body = _strip_portal_chrome(extracted_text or "")
    text_len = len(clean_body)
    if text_len >= 250:
        return False

    html_l = (html_text or "").lower()
    spa_markers = (
        "<app-root",
        "id=\"root\"",
        "id=\"app\"",
        "enable javascript",
        "javascript is required",
        "loading...",
    )
    if any(m in html_l for m in spa_markers):
        return True
    return text_len < 50


def _split_into_chunks(text: str, chunk_size: int = 650) -> list[str]:
    """Splits text along paragraph, heading, and page boundaries into ~650-char chunks."""
    if not text:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > chunk_size * 1.5:
            # Split long single paragraphs cleanly at sentence boundaries
            if current:
                chunks.append(current.strip())
                current = ""
            sentences = re.split(r"(?<=[.!?])\s+", para)
            buf = ""
            for sent in sentences:
                if buf and len(buf) + len(sent) + 1 > chunk_size:
                    chunks.append(buf.strip())
                    buf = sent
                else:
                    buf = f"{buf} {sent}".strip() if buf else sent
            if buf:
                chunks.append(buf.strip())
            continue

        if current and len(current) + len(para) + 2 > chunk_size:
            chunks.append(current.strip())
            current = para
        else:
            current = f"{current}\n\n{para}".strip() if current else para

    if current:
        chunks.append(current.strip())

    return chunks


def _clip_to_sentence_boundary(text: str, max_chars: int) -> str:
    """Clips text within max_chars, snapping to a newline or sentence boundary when possible."""
    clean = (text or "").strip()
    if len(clean) <= max_chars:
        return clean
    window = clean[:max_chars]
    floor = int(max_chars * 0.72)
    best_cut = -1
    for marker in ("\n", ". ", "; "):
        pos = window.rfind(marker, floor)
        if pos > best_cut:
            best_cut = pos + (1 if marker == ". " else 0)
    if best_cut > floor:
        return window[:best_cut].strip()
    return window.strip()


def extract_relevant_passages(
    text: str,
    query: str,
    target_terms: list[str] | None = None,
    max_total_chars: int = 1500,
) -> str:
    """Selects header + top BM25/IDF-weighted operative passages in reading order."""
    clean_text = (text or "").strip()
    if not clean_text:
        return ""
    if len(clean_text) <= max_total_chars:
        return clean_text

    chunks = _split_into_chunks(clean_text, chunk_size=650)
    if not chunks:
        return _clip_to_sentence_boundary(clean_text, max_total_chars)

    keywords, citations = _extract_query_keywords(query, target_terms)
    wants_history = bool(_HISTORICAL_QUERY_RE.search(query or ""))
    wants_proviso = bool(_APPLICABILITY_OR_THRESHOLD_QUERY_RE.search(query or ""))
    num_chunks = len(chunks)

    # Compute document frequency across chunks for BM25/IDF weighting
    chunk_tokens_list = [Counter(_tokenize(ch)) for ch in chunks]
    df: Counter[str] = Counter()
    for tok_counts in chunk_tokens_list:
        for kw in keywords:
            if tok_counts.get(kw, 0) > 0:
                df[kw] += 1

    avg_len = sum(sum(c.values()) for c in chunk_tokens_list) / max(1, num_chunks)
    k1 = 1.2
    b = 0.75

    scored_chunks: list[tuple[float, int]] = []
    for idx, ch in enumerate(chunks):
        ch_lower = ch.lower()
        tok_counts = chunk_tokens_list[idx]
        doc_len = max(1, sum(tok_counts.values()))

        bm25 = 0.0
        for kw in keywords:
            tf = tok_counts.get(kw, 0)
            if tf > 0:
                idf = math.log((num_chunks - df[kw] + 0.5) / (df[kw] + 0.5) + 1.0)
                tf_norm = (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (doc_len / avg_len)))
                bm25 += idf * tf_norm

        cit_score = sum(4.0 for cit in citations if cit in ch_lower)
        cue_bonus = sum(0.8 for cue in _OPERATIVE_CUES if cue in ch_lower)
        proviso_bonus = 1.5 if (wants_proviso and _PROVISO_CHUNK_RE.search(ch)) else 0.0
        boilerplate_penalty = sum(1.5 for bp in _BOILERPLATE_CUES if bp in ch_lower)

        # Demote CBIC bare-act amendment-history footnotes unless historical wording is requested
        footnote_penalty = 0.0
        if not wants_history:
            footnote_hits = len(_FOOTNOTE_LINE_RE.findall(ch))
            if footnote_hits > 0:
                has_subclause = bool(re.search(r"^\s*\(\d+[a-z]?\)", ch, re.MULTILINE))
                footnote_penalty = min(3.5, footnote_hits * (1.0 if has_subclause else 1.8))

        total = bm25 + cit_score + cue_bonus + proviso_bonus - boilerplate_penalty - footnote_penalty
        scored_chunks.append((total, idx))

    # Reserve short opening header (~200 chars) if not already in top chunks
    opening_header = chunks[0][:200].strip()
    positive_chunks = [(score, idx) for score, idx in scored_chunks if score > 0]
    if not positive_chunks:
        return _clip_to_sentence_boundary(clean_text, max_total_chars)

    positive_chunks.sort(key=lambda x: x[0], reverse=True)
    selected_indices: list[int] = []
    budget_used = 0 if positive_chunks[0][1] == 0 else len(opening_header) + 6

    # On applicability/threshold queries, reserve second slot for highest-scoring proviso chunk if present
    proviso_candidates = [
        (score, idx) for score, idx in positive_chunks if _PROVISO_CHUNK_RE.search(chunks[idx])
    ]
    ordered_candidates = list(positive_chunks)
    if wants_proviso and proviso_candidates and proviso_candidates[0] not in positive_chunks[:2]:
        top_proviso = proviso_candidates[0]
        ordered_candidates = [positive_chunks[0], top_proviso, *[c for c in positive_chunks if c not in (positive_chunks[0], top_proviso)]]

    for _, idx in ordered_candidates:
        if idx in selected_indices:
            continue
        chunk_len = len(chunks[idx])
        if selected_indices and budget_used + chunk_len + 6 > max_total_chars:
            continue
        selected_indices.append(idx)
        budget_used += chunk_len + 6

        # Pull immediate next chunk when a selected chunk introduces a reproduced clause
        if (
            _CONTINUATION_END_RE.search(chunks[idx].strip())
            and idx + 1 < num_chunks
            and (idx + 1) not in selected_indices
            and len(selected_indices) < 4
            and budget_used + len(chunks[idx + 1]) + 6 <= max_total_chars
        ):
            selected_indices.append(idx + 1)
            budget_used += len(chunks[idx + 1]) + 6

        if len(selected_indices) >= 4 or budget_used >= max_total_chars:
            break

    selected_indices.sort()
    parts: list[str] = []
    if 0 not in selected_indices and opening_header:
        parts.append(opening_header)
    for idx in selected_indices:
        parts.append(chunks[idx])

    assembled = "\n...\n".join(parts).strip()
    return _clip_to_sentence_boundary(assembled, max_total_chars)


def _canonical_statutory_key(url: str, title: str, text: str) -> str:
    """Identifies mirrored CBIC/IndiaCode views of the exact same Section or Rule."""
    host = (urlparse(url or "").hostname or "").lower()
    if "cbic.gov.in" not in host and "indiacode.nic.in" not in host:
        return ""
    # Strip portal breadcrumb lines like '>> GST Rules' or 'View Complete Rule:'
    body = re.sub(
        r"^(?:>>.*|central goods and services.*|view complete (?:rule|act):.*)$",
        "",
        (text or "")[:600],
        flags=re.IGNORECASE | re.MULTILINE,
    ).strip()
    head_match = re.match(r"^\*?(Section|Rule)\s+(\d+[A-Za-z]?)\b", body, flags=re.IGNORECASE)
    if head_match:
        return f"statute:{head_match.group(1).lower()}:{head_match.group(2).lower()}"
    title_match = re.match(r"^\s*(Section|Rule)\s+(\d+[A-Za-z]?)\b", (title or "").strip(), flags=re.IGNORECASE)
    if title_match:
        return f"statute:{title_match.group(1).lower()}:{title_match.group(2).lower()}"
    return ""


def _detect_legal_references(text: str) -> str:
    notifs_found = re.findall(
        r"Notification\s+No\.?\s*\d+/\d{4}[-\s]*(?:Central\s+Tax(?:\s*\(Rate\))?|Integrated\s+Tax(?:\s*\(Rate\))?|Compensation\s+Cess(?:\s*\(Rate\))?|Union\s+Territory\s+Tax(?:\s*\(Rate\))?|CT(?:\s*\(Rate\))?|IT(?:\s*\(Rate\))?)?",
        text,
        flags=re.IGNORECASE,
    )
    sections_found = re.findall(r"Section\s+\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*", text, flags=re.IGNORECASE)
    rules_found = re.findall(r"Rule\s+\d+[A-Za-z]?(?:\([0-9a-zA-Z]+\))*", text, flags=re.IGNORECASE)
    circulars_found = re.findall(r"Circular\s+No\.?\s*[\d/]+(?:\-GST)?", text, flags=re.IGNORECASE)

    if notifs_found:
        ref = ", ".join(dict.fromkeys(n.strip() for n in notifs_found[:2]))
        if sections_found:
            ref += f" (with {', '.join(dict.fromkeys(sections_found[:2]))})"
        return ref
    if sections_found:
        return ", ".join(dict.fromkeys(sections_found[:3]))
    if rules_found:
        return ", ".join(dict.fromkeys(rules_found[:3]))
    if circulars_found:
        return ", ".join(dict.fromkeys(circulars_found[:2]))
    return "General Statutory Framework"


def _detect_document_date(text: str) -> str:
    match = re.search(
        r"\b(?:\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December),?\s+20\d{2}|\d{2}[-/]\d{2}[-/]20\d{2})\b",
        text[:4000],
        flags=re.IGNORECASE,
    )
    return match.group(0) if match else "Date Not Stated in Extract"


def _detect_effective_date(text: str) -> str:
    match = re.search(
        r"(?:w\.e\.f\.?|with\s+effect\s+from|effective\s+from|shall\s+come\s+into\s+force\s+(?:on|from))\s*[:\-]?\s*(?:the\s+)?"
        r"(\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December),?\s+20\d{2}|\d{2}[./-]\d{2}[./-]20\d{2})",
        (text or "")[:12000],
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else "Effective Date Not Stated in Extract"


def compile_relevant_evidence(
    parsed_docs: list[dict[str, Any]],
    query: str,
    research_plan: dict[str, Any] | None = None,
    tier: str = "official",
    start_index: int = 1,
    max_excerpt_chars: int = 2200,
    existing_evidence: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compiles structured, query-relevant evidence records with canonical keys and truthful flags."""
    plan = research_plan or {}
    target_terms = [
        *(plan.get("target_sections") or []),
        *(plan.get("target_rules") or []),
        *(plan.get("target_acts") or []),
    ]

    # Prefer direct static HTML/PDF over SPA explore wrappers when both represent the same statute
    ordered_docs = sorted(
        parsed_docs,
        key=lambda d: 1 if "content-page/explore-" in (d.get("url") or "").lower() else 0,
    )

    records: list[dict[str, Any]] = []
    for offset, doc in enumerate(ordered_docs):
        idx = start_index + offset
        url = doc.get("url") or ""
        full_text = doc.get("text") or ""
        doc_hash = doc.get("sha256_hash") or ""
        canonical_key = _canonical_statutory_key(url, doc.get("title") or "", full_text)

        domain = (urlparse(url).hostname or "").lower()
        doc_tier = doc.get("source_tier") or tier
        _, _, authority = settings.get_domain_authority_info(domain)
        if doc_tier == "unverified_fallback":
            authority = f"Open Web Fallback ({domain or 'web'}) [Unverified]"

        fetch_status = doc.get("fetch_status") or "fetched"
        excerpt = extract_relevant_passages(
            full_text,
            query=query,
            target_terms=target_terms,
            max_total_chars=max_excerpt_chars,
        )
        legal_ref = _detect_legal_references(excerpt or full_text[:4000])
        doc_date = _detect_document_date(full_text)
        eff_date = _detect_effective_date(full_text)
        is_verified = (fetch_status == "fetched") and (doc_tier != "unverified_fallback")

        records.append({
            "source_id": f"SRC-{idx:03d}",
            "title": doc.get("title") or f"GST Source {idx}",
            "url": url,
            "authority": authority,
            "source_tier": doc_tier,
            "fetch_status": fetch_status,
            "document_type": doc.get("doc_type", "Statutory Source"),
            "section_or_rule": legal_ref,
            "excerpt": excerpt,
            "document_date": doc_date,
            "effective_date": eff_date,
            "sha256_hash": doc_hash,
            "canonical_key": canonical_key,
            "verified": is_verified,
        })

    return records


def assess_evidence_requirements(
    evidence_records: list[dict[str, Any]],
    query: str,
    research_plan: dict[str, Any] | None = None,
    min_sources: int | None = None,
    allow_snippet_fallback: bool = False,
) -> dict[str, Any]:
    """Assesses statutory sufficiency and identifies missing legal requirements (e.g. effective date, proviso) for targeted gap-fill."""
    threshold = min_sources if min_sources is not None else settings.MIN_OFFICIAL_SOURCES_SUFFICIENT
    usable = [
        e for e in evidence_records
        if e.get("fetch_status") == "fetched" and len((e.get("excerpt") or "").strip()) >= 150
    ]

    snippet_usable = (
        [
            e for e in evidence_records
            if e.get("fetch_status") == "snippet_only"
            and e.get("source_tier") in ("official", "verified_secondary")
            and len((e.get("excerpt") or "").strip()) >= 80
        ]
        if allow_snippet_fallback
        else []
    )

    if not usable and not snippet_usable:
        if evidence_records and all(e.get("fetch_status") == "spa_shell" for e in evidence_records):
            return {
                "sufficient": False,
                "reason": "Only JS-rendered SPA shells were returned; escalating source tier.",
                "missing_requirements": ["full_text"],
                "gap_queries": [],
            }
        return {
            "sufficient": False,
            "reason": "No full fetched documents with substantive text retrieved yet.",
            "missing_requirements": ["full_text"],
            "gap_queries": [],
        }

    plan = research_plan or {}
    target_terms = [
        *(plan.get("target_sections") or []),
        *(plan.get("target_rules") or []),
    ]
    verification_reqs = [str(r).lower() for r in (plan.get("verification_requirements") or [])]
    keywords, citations = _extract_query_keywords(query, target_terms)
    specific_keywords = [kw for kw in keywords if kw not in _GENERIC_QUERY_WORDS] or keywords
    query_wants_customs = any(k in (query or "").lower() for k in ("customs", "sez", "icegate", "dgft", "import", "export"))

    relevant_count = 0
    seen_unique_keys: set[str] = set()
    has_delegating_only = False
    has_concrete_threshold = False
    has_effective_date = False
    has_proviso_text = False
    has_official_relevant = False
    has_direct_tax_2025 = False

    for rec in usable:
        text_l = f"{rec.get('title', '')} {rec.get('excerpt', '')}".lower()
        if not query_wants_customs and "customs act" in text_l and "cgst" not in text_l and "igst" not in text_l and "income-tax" not in text_l:
            continue
        kw_matches = sum(1 for kw in specific_keywords if kw in text_l)
        cit_matches = sum(1 for cit in citations if _citation_matches_text(cit, text_l))
        if cit_matches >= 1 or kw_matches >= min(2, max(1, len(specific_keywords))):
            dedup_key = (
                rec.get("canonical_key")
                or _canonical_statutory_key(rec.get("url", ""), rec.get("title", ""), rec.get("excerpt", ""))
                or rec.get("sha256_hash")
                or rec.get("url")
                or rec.get("source_id")
            )
            if dedup_key not in seen_unique_keys:
                seen_unique_keys.add(dedup_key)
                relevant_count += 1
            if rec.get("source_tier") == "official":
                has_official_relevant = True
            if _DELEGATING_RULE_RE.search(text_l):
                has_delegating_only = True
            if _CONCRETE_THRESHOLD_RE.search(text_l):
                has_concrete_threshold = True
            eff_str = str(rec.get("effective_date") or "")
            if (eff_str and "not stated" not in eff_str.lower()) or _EFFECTIVE_EVIDENCE_CUE_RE.search(text_l):
                has_effective_date = True
            if _PROVISO_CHUNK_RE.search(text_l):
                has_proviso_text = True
            if "income-tax act, 2025" in text_l or "section 393" in text_l or "393(" in text_l:
                has_direct_tax_2025 = True

    if (
        _THRESHOLD_QUERY_RE.search(query or "")
        and has_delegating_only
        and not has_concrete_threshold
    ):
        primary_target = (plan.get("target_sections") or [None])[0] or "GST"
        return {
            "sufficient": False,
            "reason": (
                "Retrieved rule/section delegates thresholds to Government notifications not yet matched; "
                "continuing retrieval."
            ),
            "missing_requirements": ["threshold_notification"],
            "gap_queries": [f"{primary_target} notification threshold crore effective date"],
        }

    primary_target = (plan.get("target_sections") or [None])[0] or " ".join(specific_keywords[:3]) or "GST"
    missing_reqs: list[str] = []
    gap_queries: list[str] = []

    needs_date_check = bool(
        _DATE_OR_AMENDMENT_QUERY_RE.search(query or "")
        or any("date" in r or "notification" in r or "effective" in r for r in verification_reqs)
    )
    if needs_date_check and not has_effective_date:
        missing_reqs.append("effective_date")
        gap_queries.append(f"{primary_target} notification effective date w.e.f.")

    needs_proviso_check = bool(
        _PROVISO_GAP_QUERY_RE.search(query or "")
        or any("proviso" in r or "exception" in r or "coverage" in r for r in verification_reqs)
    )
    if needs_proviso_check and not has_proviso_text:
        missing_reqs.append("proviso_or_exception")
        gap_queries.append(f"{primary_target} proviso exception irrespective")

    if re.search(r"\b194q\b", query or "", re.IGNORECASE) and not has_direct_tax_2025:
        missing_reqs.append("direct_tax_2025_mapping")
        gap_queries.append("Section 393 Income-tax Act 2025 194Q effective date")

    if relevant_count >= 1 and has_official_relevant and not missing_reqs and min_sources is None:
        if relevant_count >= threshold or (has_concrete_threshold and has_effective_date):
            return {
                "sufficient": True,
                "reason": f"Authoritative official evidence settled open requirements ({relevant_count} source(s)).",
                "missing_requirements": [],
                "gap_queries": [],
            }

    if relevant_count >= threshold:
        if missing_reqs and not allow_snippet_fallback:
            return {
                "sufficient": False,
                "reason": f"Open requirement(s) unresolved ({', '.join(missing_reqs)}); running targeted gap-fill.",
                "missing_requirements": missing_reqs,
                "gap_queries": normalize_llm_search_queries(gap_queries, max_queries=3),
            }
        return {
            "sufficient": True,
            "reason": f"Found {relevant_count} relevant unique full-text sources.",
            "missing_requirements": missing_reqs,
            "gap_queries": [],
        }

    if relevant_count >= 1 and has_official_relevant and threshold <= 1 and not missing_reqs:
        return {
            "sufficient": True,
            "reason": "Found authoritative official statutory match.",
            "missing_requirements": [],
            "gap_queries": [],
        }

    if allow_snippet_fallback and snippet_usable:
        snippet_relevant = 0
        for rec in snippet_usable:
            text_l = f"{rec.get('title', '')} {rec.get('excerpt', '')}".lower()
            kw_matches = sum(1 for kw in specific_keywords if kw in text_l)
            cit_matches = sum(1 for cit in citations if _citation_matches_text(cit, text_l))
            if cit_matches >= 1 or kw_matches >= min(2, max(1, len(specific_keywords))):
                dedup_key = rec.get("url") or rec.get("source_id")
                if dedup_key not in seen_unique_keys:
                    seen_unique_keys.add(dedup_key)
                    snippet_relevant += 1
        if relevant_count + snippet_relevant >= min(1, threshold):
            return {
                "sufficient": True,
                "reason": (
                    f"Proceeding with {relevant_count} full-text + {snippet_relevant} substantive "
                    "Tier 1/2 snippet fallback source(s)."
                ),
                "missing_requirements": missing_reqs,
                "gap_queries": [],
            }

    return {
        "sufficient": False,
        "reason": (
            f"Only {relevant_count} relevant unique full-text source(s) matched (need {threshold}); "
            "escalating to fallback tier."
        ),
        "missing_requirements": missing_reqs,
        "gap_queries": normalize_llm_search_queries(gap_queries, max_queries=3),
    }


def is_evidence_sufficient(
    evidence_records: list[dict[str, Any]],
    query: str,
    research_plan: dict[str, Any] | None = None,
    min_sources: int | None = None,
    allow_snippet_fallback: bool = False,
) -> tuple[bool, str]:
    """Determines whether retrieved evidence is sufficient or should escalate/gap-fill."""
    assessment = assess_evidence_requirements(
        evidence_records=evidence_records,
        query=query,
        research_plan=research_plan,
        min_sources=min_sources,
        allow_snippet_fallback=allow_snippet_fallback,
    )
    return bool(assessment["sufficient"]), str(assessment["reason"])
