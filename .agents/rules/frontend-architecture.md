# Frontend Architecture & UX Invariants

## Stack & Separation
1. **Node + React + TypeScript (Vite)**: The web frontend lives in `frontend/` using Vite, React, and TypeScript (never Streamlit). It communicates with the FastAPI backend via `/api/v1/*` REST and SSE endpoints (proxied via `/api` in Vite dev config).

## Streaming & Responsiveness
2. **Dual Streaming + Standard Mode**: Keep both SSE streaming (`POST /api/v1/chat/stream`) and non-streaming (`POST /api/v1/chat`) supported in the React client, exposed via a user-controlled Streaming toggle in the composer.

## Inline Display & Timing (ChatGPT / Gemini Style)
3. **Inline Advisory + Collapsible Evidence Dropdown**: Never wrap the assistant advisory response itself or active pipeline progress inside a dropdown; render pipeline progress as a compact inline status line and the advisory directly in the chat stream. Keep `Retrieved Legal Evidence` inside a clean, collapsed-by-default dropdown showing source count, confidence score, and audit status in its toggle header.
4. **Generation Timing Tracking**: Measure live elapsed time (`performance.now()`) during active generation and display a subtle ChatGPT/Gemini-style `"Generated in X.Xs"` metadata badge on completed and historical responses (hydrated from `localStorage` and/or `execution_trace` durations via `/api/v1/research/{research_id}`).
