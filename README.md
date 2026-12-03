# GST Practice Copilot – India
### Full-Stack Local-First AI GST Legal Research & Advisory Agent

**GST Practice Copilot** is a local-first AI legal research and advisory application built for Indian Chartered Accountants (CAs), tax advocates, and GST practitioners.

It performs date-aware statutory research across official CBIC, GST Council, and GSTN portals (plus curated secondary commentary when needed), extracts BM25-ranked passages with SHA-256 verification, synthesizes crisp plain-English advisories anchored to verified URLs, runs a risk-gated verification audit, and scores citation confidence.

---

## Key Capabilities

- **3-Tier Authority & Retrieval Engine**: Searches Tier 1 `official` domains (`taxinformation.cbic.gov.in`, `cbic.gov.in`, `gst.gov.in`, `gstcouncil.gov.in`, `einvoice1.gst.gov.in`, courts/tribunals) first, escalating to Tier 2 `verified_secondary` sources (and optional Tier 3 `unverified_fallback` if enabled) only when official sources are insufficient.
- **Playwright JS-SPA Rendering + Resilient HTTPX Fetching**: Handles both static statutory HTML/PDFs (PyMuPDF + BeautifulSoup4) and JavaScript-rendered portals via headless Chromium batch rendering (`fetcher.py`).
- **Date-Aware & Footnote-Safe Legal Reasoning**: Distinguishes current operative statutory text from historical CBIC amendment footnotes (`Substituted ...` / `Omitted ...`), notification vs. effective dates, and Finance Act amendments (e.g., Section 16(4)/(5), Section 54(15)).
- **Risk-Gated Answer Verification (Call #3) & Citation Auditing**:
  - `verify_answer` runs a fast micro-audit when answers involve amendment footnotes, numeric/date claims, or missing official sources, surfacing a `Verification Audit Alert` on discrepancies.
  - `validate_citations` deterministically resolves `[Label](SRC-XXX)` references to fetched URLs, strips ungrounded external links, checks verdict-reasoning consistency, and computes a deduplicated `confidence_score`.
- **Smart Clarification & Topic-Switch Guard**: Asks concise clarifying questions when client-specific facts fundamentally change the legal outcome, while automatically detecting unrelated new questions so previous clarification threads do not bleed across topics.
- **SSRF & Client Privacy Protection**: Filters private/loopback/link-local IPs via DNS resolution and masks GSTINs, PANs, emails, and Indian phone numbers (`sanitize_search_query`) before dispatching search queries.
- **OpenAI-Compatible & Filesystem-First**: Uses `langchain-openai.ChatOpenAI` for any OpenAI-compatible local or cloud endpoint (Ollama, vLLM, llama.cpp, Cloudflare Workers AI, DeepInfra), with zero SQL or vector database dependencies—persisting atomic JSONL conversations and session artifacts via `filelock`.

---

## Architecture Overview

```
┌────────────────────────────────────────────────────────┐
│           Layer A: React + TypeScript UI               │
│   - Chat interface & 6-stage inline SSE tracker        │
│   - Streaming / Standard mode toggle & live timer      │
│   - Engine Status, Connection Details & Sessions       │
│   - Inline Tiered Evidence Grid & Confidence badge     │
│   - Markdown advisory copy                               │
└──────────────────────────┬─────────────────────────────┘
                           │ HTTP / SSE REST
┌──────────────────────────▼─────────────────────────────┐
│               Layer B: FastAPI Backend                 │
│   - /api/v1/chat & /api/v1/chat/stream (SSE)           │
│   - /api/v1/conversations (JSONL CRUD)                 │
│   - /api/v1/research/{research_id} (Artifact viewer)   │
│   - /api/v1/health & /api/v1/config/status             │
└──────────────────────────┬─────────────────────────────┘
                           │ Graph Invocation
┌──────────────────────────▼─────────────────────────────┐
│          Layer C: 6-Node LangGraph Engine              │
│   1. understand_query      4. verify_answer            │
│   2. retrieve_evidence     5. validate_citations       │
│   3. synthesize_answer     6. save_session             │
│      └─ tiered retry loop ─┘                           │
└────────────────────────────────────────────────────────┘
```

---

## The 6-Node LangGraph Pipeline

1. **`understand_query`** *(LLM Call #1 via `research_llm_factory`)*: Loads active conversation context, detects clarification replies vs. topic switches, classifies GST topics/FY/sections, triggers one-shot clarification if essential client facts are missing, or generates sanitized search queries (with deterministic heuristic fallback).
2. **`retrieve_evidence`**: Searches `official` domains first via SearXNG (or `mock` in offline tests), reranks hits, fetches static HTML/PDFs via SSRF-safe HTTPX and JS-SPAs via Playwright, extracts BM25/IDF-weighted passages (`SRC-001`, `SRC-002`, ...), and escalates to `verified_secondary` / `unverified_fallback` if the sufficiency gate fails.
3. **`synthesize_answer`** *(LLM Call #2 via `llm_factory`)*: Formats setup/clarification/zero-evidence guidance or synthesizes a concise plain-English advisory strictly grounded in retrieved `SRC-XXX` excerpts.
4. **`verify_answer`** *(LLM Call #3 — risk-gated)*: Evaluates risk triggers (`amendment_footnote_cues`, `numeric_or_date_claims`, `no_official_source`, `missing_provision_disclaimer`, `verdict_branch_mismatch`) and runs a compact JSON audit against retrieved evidence when triggered (`ENABLE_ANSWER_VERIFICATION=risk_only`).
5. **`validate_citations`**: Resolves all `SRC-XXX` links to verified URLs, strips fabricated external URLs, checks verdict tag vs. `Why Yes` / `Why No` reasoning consistency, cross-checks cited Notification/Circular numbers, and calculates `confidence_score`.
6. **`save_session`**: Atomically appends user/assistant turns to `data/conversations/{id}.jsonl` and saves `query.json`, `research_plan.json`, `search_results.json`, `evidence.json`, `answer.md`, and `metadata.json` under `data/research_sessions/{research_id}/`.

---

## Plain-English GST Advisory Format

Every answered applicability/eligibility query follows a concise, <30B-friendly structure:
- **Direct Verdict**: Opens with `**<Verdict>** [<TAG>]`, using `[PERMITTED]` / `[NOT PERMITTED]` / `[PERMITTED SUBJECT TO CONDITIONS]` (for claims/actions) or `[APPLICABLE]` / `[NOT APPLICABLE]` / `[APPLICABLE SUBJECT TO CONDITIONS]` (for tax levies/obligations), or `[FURTHER VERIFICATION REQUIRED]`.
- **Focused Reasoning**: Crisp `**Why Yes**` and/or `**Why No (Exceptions / When Not Applicable)**` bullets grounded in active statutory wording, provisos, thresholds, and inline clickable citations.
- **Compliance / Procedural Bullets**: Added where applicable (forms, portals, timelines).
- **Verification Alert & Confidence Score**: Appends a `Verification Audit Alert` banner if Call #3 flags discrepancies, alongside a deduplicated confidence score (`0–100`) and expandable tiered source cards in the UI.

---

## Getting Started

### 1. Prerequisites
- **Python 3.11+** (Tested on Python 3.12)
- **Node.js 20+** and **npm** (for the React + TypeScript frontend)
- **SearXNG instance** (e.g., local Docker container on `http://localhost:8080` with `json` format enabled) for live web search (`SEARCH_PROVIDER=mock` available for offline testing)
- **Playwright Chromium** for JS-rendered GST portals (`playwright install chromium`)

### 2. Environment Setup

```powershell
# Navigate to the repository root
cd Research-Agent

# Create and activate a virtual environment (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Linux / macOS:
# python3 -m venv .venv
# source .venv/bin/activate

# Install Python dependencies and Playwright browser
python -m pip install --upgrade pip
pip install -r requirements.txt
playwright install chromium
```

### 3. Configuration (`.env`)

Copy `.env.example` to `.env` and set your LLM and search settings:

```powershell
copy .env.example .env   # Linux/macOS: cp .env.example .env
```

#### Key Configuration Variables (`backend/app/core/config.py`):

| Variable | Description | Default |
|---|---|---|
| `LLM_PROVIDER` | Provider protocol | `openai_compatible` |
| `LLM_BASE_URL` | Base URL of OpenAI-compatible inference endpoint | *(Empty by default)* |
| `LLM_API_KEY` | API key/token for inference server | *(Empty or `none`)* |
| `LLM_MODEL` | Served model name for answer synthesis | `default` |
| `LLM_TEMPERATURE` | Generation temperature | `0.0` |
| `LLM_TIMEOUT` | HTTP request timeout in seconds | `180` |
| `LLM_MAX_RETRIES` | Transport retry count | `2` |
| `LLM_MAX_TOKENS` | Max completion tokens for Answer Synthesis LLM | `4096` |
| `LLM_REASONING_EFFORT` | Thinking effort (`none`, `low`, `medium`) | `low` |
| `LLM_BASIC_AUTH_USERNAME` / `PASSWORD` | Optional HTTP Basic Auth for proxied endpoints | *(Empty)* |
| `RESEARCH_LLM_BASE_URL` / `MODEL` / `API_KEY` | Optional separate LLM for Call #1 & Call #3 (falls back to `LLM_*`) | *(Unset)* |
| `RESEARCH_LLM_MAX_TOKENS` | Max tokens for Query Planner LLM | `700` |
| `RESEARCH_LLM_REASONING_EFFORT` | Reasoning effort for Query Planner (`understand_query`) | `none` |
| `ENABLE_ANSWER_VERIFICATION` | Call #3 audit mode (`deterministic`, `risk_only`, `always`, `off`) | `deterministic` |
| `VERIFY_AUTO_REPAIR` | Whether Call #3 triggers an auto-repair pass on `FAIL` | `false` |
| `VERIFY_LLM_MAX_TOKENS` | Max tokens for Call #3 JSON audit | `350` |
| `SEARCH_PROVIDER` | Search adapter (`searxng` or `mock`) | `searxng` |
| `SEARXNG_BASE_URL` | Base URL of local/private SearXNG instance | `http://localhost:8080` |
| `SEARXNG_TIMEOUT` | SearXNG HTTP timeout in seconds | `30` |
| `SEARXNG_ENGINES` | Primary comma-separated SearXNG engines | `bing,yahoo` |
| `SEARXNG_FALLBACK_ENGINES` | Semicolon-separated fallback engine groups on rate-limit/CAPTCHA | `duckduckgo,startpage;brave,mojeek` |
| `SEARXNG_USE_SITE_OPERATORS` | Whether to inject `site:` clauses in SearXNG queries | `false` |
| `SEARXNG_SITE_OPERATORS_OFFICIAL_ONLY` | Apply `site:` clauses only to the `official` tier | `false` |
| `SEARCH_CACHE_TTL_SECONDS` | Persistent SearXNG cache TTL in seconds (`0` disables) | `3600` |
| `SOURCE_CACHE_TTL_SECONDS` | Persistent URL fetch cache TTL in seconds (`0` disables) | `21600` |
| `MAX_SEARCH_RESULTS` | Search results per query | `20` |
| `MAX_FETCH_SOURCES` | Top candidates fetched per tier pass | `8` |
| `MAX_RESEARCH_RETRIES` | Tier escalation passes (`official` → `verified_secondary` → fallback) | `2` |
| `MIN_OFFICIAL_SOURCES_SUFFICIENT` | Unique relevant sources needed before stopping escalation | `2` |
| `MAX_EVIDENCE_SOURCES_FOR_LLM` | Max evidence blocks passed into Call #2 prompt | `6` |
| `ENFORCE_OFFICIAL_DOMAINS` | Restrict Tier 1/2 fetching to `config/sources.yaml` | `true` |
| `ALLOW_UNVERIFIED_FALLBACK` | Enable Tier 3 open-web fallback when Tier 1 & 2 miss | `false` |
| `DATA_DIR` | Local storage root path | `./data` |

#### Example LLM Configurations:

**Ollama (Local)**:
```env
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=gemma4:26b
LLM_API_KEY=none
LLM_REASONING_EFFORT=none
```

**Cloudflare Workers AI (OpenAI-Compatible)**:
```env
LLM_BASE_URL=https://api.cloudflare.com/client/v4/accounts/<YOUR_ACCOUNT_ID>/ai/v1
LLM_API_KEY=<YOUR_CLOUDFLARE_API_TOKEN>
LLM_MODEL=@cf/google/gemma-4-26b-a4b-it
LLM_REASONING_EFFORT=none
```

**vLLM / llama.cpp / DeepInfra**:
```env
LLM_BASE_URL=http://127.0.0.1:8000/v1
LLM_MODEL=your_model_name
LLM_API_KEY=none
```

---

## Running the Application

Launch the backend and frontend in two separate terminals:

### Terminal 1: FastAPI Backend
```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
# Linux/macOS shortcut: ./scripts/run_backend.sh
```
*Backend URL: `http://127.0.0.1:8000` (Swagger Docs: `http://127.0.0.1:8000/docs`)*

### Terminal 2: React + TypeScript Frontend (Vite)
```powershell
cd frontend
npm install
npm run dev
# Linux/macOS shortcut from repo root: ./scripts/run_frontend.sh
```
*Frontend URL: `http://localhost:5173` (proxies `/api` to `http://127.0.0.1:8000`)*

---

## Testing & Code Quality

The repository includes **89 automated tests** across 11 test modules mocking external search/HTTP calls and LLMs so the suite runs hermetically:

```powershell
# Run full pytest test suite
pytest -v

# Run Ruff lint checks
ruff check .
```

---

## Project Structure

```
Research-Agent/
├── backend/
│   └── app/
│       ├── main.py                     # FastAPI entrypoint, health & config status
│       ├── api/                        # REST & SSE streaming routers
│       │   ├── chat.py                 # /api/v1/chat & /api/v1/chat/stream (SSE)
│       │   ├── conversations.py        # /api/v1/conversations CRUD
│       │   └── research.py             # /api/v1/research/{research_id}
│       ├── agents/
│       │   ├── graph.py                # 6-node LangGraph tiered state graph
│       │   ├── state.py                # Pydantic ResearchState definition
│       │   ├── prompts.py              # <30B hardened GST prompts (Calls #1-#3)
│       │   └── nodes/                  # 6 orchestration nodes
│       │       ├── understand_query.py
│       │       ├── retrieve_evidence.py
│       │       ├── synthesize_answer.py
│       │       ├── verify_answer.py
│       │       ├── validate_citations.py
│       │       └── save_session.py
│       ├── llm/
│       │   └── factory.py              # OpenAI-compatible ChatOpenAI factory & streaming
│       ├── tools/
│       │   ├── source_validator.py     # Anti-SSRF DNS filter & 3-tier validator
│       │   ├── fetcher.py              # Safe async HTTPX + Playwright batch renderer
│       │   ├── html_parser.py          # BeautifulSoup4 statutory extractor
│       │   ├── pdf_parser.py           # PyMuPDF circular/notification extractor
│       │   ├── evidence_extractor.py   # BM25 passage scorer, dedup & sufficiency gate
│       │   └── search/                 # Search adapters & PII sanitizer
│       │       ├── base.py
│       │       ├── searxng_adapter.py
│       │       └── mock_adapter.py
│       ├── storage/                    # Filesystem persistence engine
│       │   ├── conversations.py        # Atomic JSONL conversation store
│       │   ├── research.py             # Research session artifact store
│       │   └── source_cache.py         # SHA-256 indexed document cache
│       ├── schemas/                    # Pydantic API request/response models
│       └── core/                       # Settings & correlated logging utilities
│
├── frontend/
│   ├── index.html                      # Vite HTML entrypoint
│   ├── package.json                    # React 19, TypeScript, Vite dependencies
│   ├── vite.config.ts                  # Dev server (:5173) & /api proxy to FastAPI
│   └── src/
│       ├── App.tsx                     # Chat workspace, banners & layout
│       ├── components/
│       │   ├── ChatMessage.tsx         # Inline advisory, live timer & action bar
│       │   ├── Composer.tsx            # Input box, Streaming toggle & persona selector
│       │   ├── EvidenceGrid.tsx        # Flat inline tiered source cards
│       │   └── Sidebar.tsx             # Engine status, connection details & sessions
│       ├── hooks/
│       │   └── useChatController.ts    # Streaming/standard state, timer & hydration
│       ├── services/
│       │   └── api.ts                  # Typed REST + SSE ReadableStream client
│       ├── types/
│       │   └── api.ts                  # TypeScript API & SSE contracts
│       └── utils/
│           └── timing.ts               # Elapsed time formatting & persistence
│
├── config/
│   └── sources.yaml                    # 3-tier GST official & verified secondary registry
├── data/                               # Local persistence (gitignored)
│   ├── conversations/
│   ├── research_sessions/
│   └── downloaded_sources/
├── tests/                              # 89 automated Pytest tests (11 files)
├── scripts/                            # Linux/macOS run_backend.sh & run_frontend.sh
├── .env.example                        # Template environment variables
├── requirements.txt
├── pytest.ini
├── ruff.toml
└── README.md
```

---

## Security & Professional Disclaimers

1. **Anti-SSRF & Network Isolation**: Only domains permitted by `config/sources.yaml` (unless `ALLOW_UNVERIFIED_FALLBACK=true`) can be fetched, and DNS resolution blocks private, loopback, and link-local IPs.
2. **Client Confidentiality**: `sanitize_search_query` strips 15-digit GSTINs, 10-digit PANs, email addresses, and phone numbers before sending search queries externally.
3. **No Professional Liability**: This tool is a practitioner research copilot—all statutory interpretations, notification numbers, and court citations must be independently verified by a qualified Chartered Accountant or Advocate before client advice or tax filings.
