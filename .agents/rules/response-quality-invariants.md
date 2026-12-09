# GST Practice Copilot Response Quality Invariants

## Evidence Pipeline Quality Gates
1. **Evidence Budget & Signal Density (<30B Models)**: The LLM prompt evidence window is budget-capped (`_MAX_PROMPT_EVIDENCE_TOTAL_CHARS`). Always deduplicate mirrored statutory URLs (e.g., `/content/html/...` vs `/content-page/explore-...`) before filling evidence slots, and clip excerpts at sentence/newline boundaries rather than truncating mid-clause.
2. **Footnote vs. Operative Statutory Text**: In `extract_relevant_passages()`, CBIC bare-act amendment footnotes (`1. Substituted ... for "..."`) often have high keyword density (`Notification`, `Substituted`, `Section`). Demote pure amendment-footnote chunks unless historical/repealed law is explicitly requested, and retain adjacent operative sub-section clauses so repealed wording is never surfaced as current law.
3. **Intent-Aware Sufficiency Gate**: Never stop retrieval purely because two URLs from the same rule/section passed `MIN_OFFICIAL_SOURCES_SUFFICIENT`. When a query asks about a numeric threshold, turnover limit, or rate and official hits only contain delegating rule language (`"as may be notified by the Government"`), escalate or run additional queries to fetch the governing notification.

## Response Accuracy & Verification
4. **Context-Driven Conclusion & Internal Consistency**: Use `**Yes**` / `**No**` only on categorical binary questions where stated facts and law yield a clear Yes or No, without forced bracketed status tags (`[PERMITTED]` / `[APPLICABLE]`) or `**Why Yes**` / `**Why No**` headings. Keep conclusions and supporting statutory bullets internally consistent, non-contradictory, and scoped strictly to the user's facts.
5. **Evidence-Only Provision Grounding, Link Alignment & Cutoff Guard**: Enforce exact sub-clause/subsection citation matching strictly against retrieved `evidence_records` (`provision_audit.py`), verify `[Label](SRC-XXX)` anchors match that record's own provisions/Act, guard `finish_reason == "length"` stream cutoffs, and strip leaked UI/prompt headers before delivery.
6. **Universal Citation Link Resolution**: Post-generation citation audit in `validate_citations.py` must resolve `[Label](SRC-XXX)`, `[SRC-XXX]`, `(SRC-XXX)`, and `[Label, SRC-XXX]` patterns into verified URLs and strip ungrounded external links.

## Search, Latency & Retrieval Architecture
7. **Zero-VRAM Retrieval (No Live Vector Store)**: Do not add a neural embedding model or vector DB for live web-fetched documents on `<30B` setups; rely on CPU-side structural statutory parsing and GST synonym-expanded BM25 (`<5ms`, zero VRAM contention).
8. **SPA Pre-Classification & Section Targeting**: Inject detected `target_sections` / threshold terms into search queries when omitted by the planner, and pre-route known JS-SPA official paths directly to Playwright rendering to avoid wasted HTTPX round-trips.
