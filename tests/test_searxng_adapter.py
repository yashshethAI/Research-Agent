from __future__ import annotations

import httpx
import pytest

from backend.app.agents.nodes.retrieve_evidence import retrieve_evidence_node
from backend.app.agents.state import ResearchState
from backend.app.core.config import settings
from backend.app.tools.fetcher import FetchedDocument, safe_fetcher
from backend.app.tools.search.base import (
    SearchNotConfiguredError,
    SearchResult,
    SearchServiceUnavailableError,
)
from backend.app.tools.search.searxng_adapter import (
    SearXNGSearchAdapter,
    _result_cache,
    clear_search_caches,
)
from backend.app.tools.source_validator import source_validator


@pytest.fixture(autouse=True)
def _clear_searxng_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    clear_search_caches(tmp_path / "source_cache" / "search_cache")
    yield
    clear_search_caches(tmp_path / "source_cache" / "search_cache")


class _FakeAsyncClient:
    """Minimal async httpx client stub capturing GET calls."""

    def __init__(self, handler, **kwargs):
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, params=None, headers=None):
        return self._handler(url, params or {}, headers or {})


@pytest.mark.asyncio
async def test_searxng_raises_when_base_url_empty():
    adapter = SearXNGSearchAdapter(base_url="")
    with pytest.raises(SearchNotConfiguredError):
        await adapter.search("Section 16(4) CGST Act")


@pytest.mark.asyncio
async def test_searxng_search_parses_results_and_sanitizes_pii(monkeypatch):
    captured_calls: list[tuple[str, dict]] = []

    def handler(url, params, headers):
        captured_calls.append((url, params))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Section 16 CGST Act",
                        "url": "https://taxinformation.cbic.gov.in/sec16.html",
                        "content": "Eligibility and conditions for taking ITC.",
                        "score": 4.0,
                    },
                    {
                        "title": "Circular 211/5/2024-GST",
                        "url": "https://www.cbic.gov.in/circular-211.pdf",
                        "content": "Retrospective relief under Section 16(5).",
                        "score": 6.5,
                    },
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080/", engines="google,duckduckgo")
    results = await adapter.search(
        query="ITC claim for 27AABCU9603R1ZN site:taxinformation.cbic.gov.in",
        domains=["taxinformation.cbic.gov.in", "cbic.gov.in"],
        max_results=5,
        time_range="year",
    )

    assert len(captured_calls) == 1
    req_url, req_params = captured_calls[0]
    assert req_url == "http://localhost:8080/search"
    assert req_params["format"] == "json"
    assert req_params["time_range"] == "year"
    assert req_params["engines"] == "google,duckduckgo"
    assert "[REDACTED_GSTIN]" in req_params["q"]
    assert "27AABCU9603R1ZN" not in req_params["q"]
    assert req_params["q"].count("site:") == 1

    assert len(results) == 2
    assert results[0].url == "https://www.cbic.gov.in/circular-211.pdf"
    assert results[0].domain == "www.cbic.gov.in"
    assert results[0].score == 6.5
    assert results[1].snippet == "Eligibility and conditions for taking ITC."


@pytest.mark.asyncio
async def test_searxng_injects_site_clauses_when_enabled(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=True)
    await adapter.search(
        query="Section 16(4) judgment",
        domains=["sci.gov.in", "www.sci.gov.in", "gstat.gov.in"],
        time_range="invalid_range",
    )

    assert len(captured_queries) == 1
    q = captured_queries[0]
    assert "(site:sci.gov.in OR site:gstat.gov.in)" in q
    assert "www.sci.gov.in" not in q


@pytest.mark.asyncio
async def test_searxng_skips_site_clauses_by_default(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=False)
    await adapter.search(
        query="GSTR-9C due date FY 2025-26",
        domains=settings.official_domains,
    )

    assert captured_queries == ["GSTR-9C due date FY 2025-26"]
    assert "site:" not in captured_queries[0]


@pytest.mark.asyncio
async def test_searxng_chunks_tier1_domains_and_deduplicates(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        if "taxinformation.cbic.gov.in" in params["q"]:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "CBIC Sec 16",
                            "url": "https://taxinformation.cbic.gov.in/sec16",
                            "content": "Statutory text",
                            "score": 3.0,
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "CBIC Sec 16 Duplicate",
                        "url": "https://taxinformation.cbic.gov.in/sec16",
                        "content": "Statutory text",
                        "score": 5.0,
                    },
                    {
                        "title": "India Code CGST Act",
                        "url": "https://www.indiacode.nic.in/handle/cgst",
                        "content": "Bare Act text",
                        "score": 4.0,
                    },
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=True)
    results = await adapter.search(query="ITC judgment", domains=settings.official_domains, max_results=10)

    assert len(captured_queries) == 2
    assert len(results) == 2
    assert results[0].url == "https://taxinformation.cbic.gov.in/sec16"
    assert results[0].score == 5.0
    assert results[1].url == "https://www.indiacode.nic.in/handle/cgst"


@pytest.mark.asyncio
async def test_searxng_sequential_chunk_skips_group2_when_group1_has_5_hits(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": f"Doc {i}",
                        "url": f"https://taxinformation.cbic.gov.in/doc-{i}",
                        "content": "Statutory text",
                        "score": float(i),
                    }
                    for i in range(1, 6)
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=True)
    results = await adapter.search(query="ITC judgment", domains=settings.official_domains, max_results=10)

    assert len(captured_queries) == 1
    assert len(results) == 5


@pytest.mark.asyncio
async def test_searxng_ttl_cache_deduplicates_identical_queries(monkeypatch):
    call_count = 0

    def handler(url, params, headers):
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "CBIC Notice",
                        "url": "https://www.cbic.gov.in/notice.pdf",
                        "content": "Due date extension",
                        "score": 5.0,
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))
    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=False)

    res1 = await adapter.search("GSTR-9C due date", time_range="year")
    res2 = await adapter.search("GSTR-9C due date", time_range="year")
    assert call_count == 1
    assert len(res1) == 1 and len(res2) == 1
    assert res1[0].url == res2[0].url


@pytest.mark.asyncio
async def test_searxng_open_web_fallback_runs_without_site_clause(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080")
    await adapter.search(query="Section 16(5) retrospective ITC", domains=[])

    assert captured_queries == ["Section 16(5) retrospective ITC"]


@pytest.mark.asyncio
async def test_searxng_error_handling_http_403_and_connect_error(monkeypatch):
    def handler_403(url, params, headers):
        return httpx.Response(403, text="Forbidden")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_403, **kwargs))
    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080")
    with pytest.raises(RuntimeError, match="403 Forbidden"):
        await adapter.search("CGST Section 16")

    def handler_conn_err(url, params, headers):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_conn_err, **kwargs))
    with pytest.raises(RuntimeError, match="Failed to reach SearXNG"):
        await adapter.search("CGST Section 16")


@pytest.mark.asyncio
async def test_searxng_health_check_variants(monkeypatch):
    def handler_config_ok(url, params, headers):
        return httpx.Response(200, json={"instance_name": "LocalSearXNG", "version": "2026.1"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_config_ok, **kwargs))
    ok, msg = await SearXNGSearchAdapter(base_url="http://localhost:8080").health_check()
    assert ok is True
    assert "LocalSearXNG" in msg

    def handler_healthz_fallback(url, params, headers):
        if url.endswith("/config"):
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, text="OK")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_healthz_fallback, **kwargs))
    ok2, msg2 = await SearXNGSearchAdapter(base_url="http://localhost:8080").health_check()
    assert ok2 is True
    assert "reachable" in msg2

    ok_empty, msg_empty = await SearXNGSearchAdapter(base_url="").health_check()
    assert ok_empty is False
    assert "not configured" in msg_empty


@pytest.mark.asyncio
async def test_retrieve_evidence_tier1_filters_domains_and_respects_time_range(monkeypatch):
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    captured_time_ranges: list[str | None] = []

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        captured_time_ranges.append(time_range)
        return [
            SearchResult(
                title="Official CBIC",
                url="https://taxinformation.cbic.gov.in/sec16",
                snippet="Section 16(4) official text",
                domain="taxinformation.cbic.gov.in",
                score=5.0,
            ),
            SearchResult(
                title="Unofficial Blog",
                url="https://randomblog.example.com/gst-post",
                snippet="Blog text",
                domain="randomblog.example.com",
                score=8.0,
            ),
        ]

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Section 16(4) CGST Act</h1><p>Eligibility conditions for input tax credit under Section 16(4) and Section 16(5) retrospective relief.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="hash123456",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(
        source_validator,
        "validate_url",
        lambda url, allow_unverified=False: ("taxinformation.cbic.gov.in" in url, "mock validation"),
    )
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    state = ResearchState(
        query="Current Section 16(4) amendment",
        search_queries=["Section 16(4) CGST Act"],
        search_tier="official",
        search_time_range=None,
    )
    out = await retrieve_evidence_node(state)
    assert out["current_step"] == "retrieve_evidence"
    # No blind time_range="year" on "Current" / "amendment"
    assert captured_time_ranges == [None]
    assert len(out["evidence_records"]) == 1
    assert out["evidence_records"][0]["url"] == "https://taxinformation.cbic.gov.in/sec16"
    assert out["evidence_records"][0]["source_tier"] == "official"


@pytest.mark.asyncio
async def test_retrieve_evidence_escalates_tier1_to_tier2_and_tier3(monkeypatch):
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "ALLOW_UNVERIFIED_FALLBACK", True)

    async def mock_empty_search(self, query, domains=None, max_results=10, time_range=None):
        return []

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_empty_search)

    # Pass 1: official -> escalates to verified_secondary
    state1 = ResearchState(query="Corporate guarantee valuation", search_queries=["corporate guarantee rule 28(2)"], search_tier="official", retry_count=0)
    out1 = await retrieve_evidence_node(state1)
    assert out1["should_refine_search"] is True
    assert out1["search_tier"] == "verified_secondary"
    assert out1["retry_count"] == 1

    # Pass 2: verified_secondary -> escalates to unverified_fallback because ALLOW_UNVERIFIED_FALLBACK=True
    state2 = ResearchState(
        query="Corporate guarantee valuation",
        search_queries=out1["search_queries"],
        search_tier=out1["search_tier"],
        retry_count=out1["retry_count"],
        attempted_tiers=out1["attempted_tiers"],
    )
    out2 = await retrieve_evidence_node(state2)
    assert out2["should_refine_search"] is True
    assert out2["search_tier"] == "unverified_fallback"
    assert out2["retry_count"] == 2

    # When ALLOW_UNVERIFIED_FALLBACK is False, stops after verified_secondary
    monkeypatch.setattr(settings, "ALLOW_UNVERIFIED_FALLBACK", False)
    out2_disabled = await retrieve_evidence_node(state2)
    assert out2_disabled["should_refine_search"] is False


@pytest.mark.asyncio
async def test_searxng_detects_unresponsive_rate_limit_engines(monkeypatch):
    def handler_rate_limited(url, params, headers):
        return httpx.Response(
            200,
            json={
                "results": [],
                "unresponsive_engines": [["duckduckgo", "CAPTCHA"], ["google cse", "Suspended: too many requests"]],
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_rate_limited, **kwargs))
    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080")
    with pytest.raises(RuntimeError, match="blocked/rate-limited"):
        await adapter.search("corporate guarantee GST")

    # Verify retrieve_evidence records SearchEngineRateLimitError cleanly in node_errors and halts pointless tier loop
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    state = ResearchState(query="corporate guarantee GST", search_queries=["corporate guarantee rule 28(2)"], search_tier="official")
    out = await retrieve_evidence_node(state)
    assert out["should_refine_search"] is False
    assert any(err["error_type"] == "SearchEngineRateLimitError" for err in out["node_errors"])


@pytest.mark.asyncio
async def test_retrieve_evidence_reuses_pool_on_tier_escalation(monkeypatch):
    """Verify Tier 2 escalation promotes pre-discovered Tier 2 URLs from state.search_results."""
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    search_calls: list[str] = []

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        search_calls.append(query)
        return []

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Rule 28(2) Corporate Guarantee</h1><p>Taxmann analysis of Rule 28(2) CGST Rules and Circular 225/19/2024-GST.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="poolhash123",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(source_validator, "validate_url", lambda url, allow_unverified=False: (True, "ok"))
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    # Simulate Tier 1 already stored a Tier 2 Taxmann URL in state.search_results
    state = ResearchState(
        query="Corporate guarantee Rule 28(2)",
        search_queries=["corporate guarantee rule 28(2)"],
        search_tier="verified_secondary",
        retry_count=1,
        search_results=[
            {
                "title": "Taxmann Rule 28(2) Analysis",
                "url": "https://www.taxmann.com/post/rule-28-2-corporate-guarantee",
                "snippet": "Rule 28(2) valuation analysis",
                "domain": "www.taxmann.com",
                "score": 6.0,
                "source_tier": "verified_secondary",
            }
        ],
    )
    out = await retrieve_evidence_node(state)
    assert len(out["evidence_records"]) >= 1
    assert any("taxmann.com" in r["url"] for r in out["evidence_records"])


@pytest.mark.asyncio
async def test_retrieve_evidence_early_stops_at_5_hits_and_cleans_tier_hints(monkeypatch):
    """Verify retrieve_evidence skips query 1 once query 0 yields >=5 hits and avoids noisy gov.in suffix."""
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "SEARXNG_USE_SITE_OPERATORS", False)
    search_queries_sent: list[str] = []

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        search_queries_sent.append(query)
        return [
            SearchResult(
                title=f"GST Doc {i}",
                url=f"https://www.cbic.gov.in/doc-{i}.pdf",
                snippet="GST effective date 1 July 2017",
                domain="www.cbic.gov.in",
                score=float(10 - i),
            )
            for i in range(5)
        ]

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>GST Introduction</h1><p>Goods and Services Tax was implemented in India on 1 July 2017 under the Constitution 101st Amendment Act.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="earlystophash",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(source_validator, "validate_url", lambda url, allow_unverified=False: (True, "ok"))
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    state = ResearchState(
        query="when was GST introduced in India",
        search_queries=["when was GST introduced in India", "GST rollout date 1 July 2017"],
        search_tier="official",
    )
    out = await retrieve_evidence_node(state)

    assert len(search_queries_sent) == 1
    assert search_queries_sent[0] == "when was GST introduced in India"
    assert "gov.in" not in search_queries_sent[0]
    assert len(out["evidence_records"]) == 5


@pytest.mark.asyncio
async def test_searxng_skips_malformed_urls_without_hostname(monkeypatch):
    def handler(url, params, headers):
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Broken Brave Redirect",
                        "url": "http:///go/v1/abc123",
                        "content": "Broken redirect",
                        "score": 9.0,
                    },
                    {
                        "title": "Valid GST History",
                        "url": "https://www.gst.gov.in/about/gst/history",
                        "content": "GST history",
                        "score": 5.0,
                    },
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))
    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", engines="bing,yahoo", use_site_operators=False)
    results = await adapter.search("what is GST implemented India")
    assert len(results) == 1
    assert results[0].url == "https://www.gst.gov.in/about/gst/history"


@pytest.mark.asyncio
async def test_searxng_retries_transient_connect_error_and_recovers(monkeypatch):
    import asyncio

    attempts = 0

    async def no_sleep(_):
        return None

    def handler(url, params, headers):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise httpx.ConnectError("All connection attempts failed")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "CBIC Circular",
                        "url": "https://www.cbic.gov.in/circular.pdf",
                        "content": "SAC code 9994",
                        "score": 5.0,
                    }
                ]
            },
        )

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", engines="bing,yahoo", use_site_operators=False)
    results = await adapter.search("SAC code waste management")
    assert attempts == 3
    assert len(results) == 1


@pytest.mark.asyncio
async def test_searxng_unavailable_fails_fast_without_tier_escalation(monkeypatch):
    import asyncio

    from backend.app.agents.nodes.synthesize_answer import synthesize_answer_node
    from backend.app.llm.factory import llm_factory

    async def no_sleep(_):
        return None

    def handler_down(url, params, headers):
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler_down, **kwargs))
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(llm_factory, "is_configured", lambda: True)

    adapter = SearXNGSearchAdapter(base_url="http://localhost:8080", use_site_operators=False)
    with pytest.raises(SearchServiceUnavailableError):
        await adapter.search("SAC code waste management")

    state = ResearchState(
        query="SAC code waste management",
        search_queries=["SAC code waste management", "GST SAC waste"],
        search_tier="official",
    )
    out = await retrieve_evidence_node(state)
    assert out["should_refine_search"] is False
    assert "Failed to reach SearXNG" in (out.get("error_message") or "")
    assert any(err["error_type"] == "SearchServiceUnavailableError" for err in out["node_errors"])

    synth_state = state.model_copy(update=out)
    synth_out = await synthesize_answer_node(synth_state)
    assert "docker start searxng" in synth_out["final_report"]


@pytest.mark.asyncio
async def test_searxng_rotates_to_fallback_engines_on_rate_limit(monkeypatch):
    engines_seen: list[str] = []

    def handler(url, params, headers):
        eng = params.get("engines", "")
        engines_seen.append(eng)
        if eng == "bing,yahoo":
            return httpx.Response(
                200,
                json={"results": [], "unresponsive_engines": [["bing", "CAPTCHA"], ["yahoo", "too many requests"]]},
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "CBIC Waste Management",
                        "url": "https://www.cbic.gov.in/waste-sac",
                        "content": "SAC 9994 waste management",
                        "score": 6.0,
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))
    adapter = SearXNGSearchAdapter(
        base_url="http://localhost:8080",
        engines="bing,yahoo",
        fallback_engines="duckduckgo,startpage;brave,mojeek",
        use_site_operators=False,
    )
    res1 = await adapter.search("SAC code waste management")
    assert len(res1) == 1
    assert engines_seen == ["bing,yahoo", "duckduckgo,startpage"]

    # Subsequent query while bing,yahoo is in cooldown goes straight to healthy fallback
    res2 = await adapter.search("GST rate sewage disposal")
    assert len(res2) == 1
    assert engines_seen[-1] == "duckduckgo,startpage"


@pytest.mark.asyncio
async def test_searxng_persistent_disk_cache_survives_memory_clear(monkeypatch, tmp_path):
    calls = 0

    def handler(url, params, headers):
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Cached GST Doc",
                        "url": "https://www.cbic.gov.in/cached.pdf",
                        "content": "Cached statutory content",
                        "score": 5.0,
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))
    cache_dir = tmp_path / "search_cache"

    adapter1 = SearXNGSearchAdapter(
        base_url="http://localhost:8080",
        engines="bing,yahoo",
        use_site_operators=False,
        cache_ttl_seconds=3600,
        cache_dir=cache_dir,
    )
    res1 = await adapter1.search("Section 16 ITC")
    assert calls == 1
    assert len(res1) == 1

    # Simulate process restart: wipe in-memory cache only
    _result_cache.clear()
    adapter2 = SearXNGSearchAdapter(
        base_url="http://localhost:8080",
        engines="bing,yahoo",
        use_site_operators=False,
        cache_ttl_seconds=3600,
        cache_dir=cache_dir,
    )
    res2 = await adapter2.search("Section 16 ITC")
    assert calls == 1
    assert len(res2) == 1
    assert res2[0].url == "https://www.cbic.gov.in/cached.pdf"


@pytest.mark.asyncio
async def test_retrieve_evidence_ignores_portal_utility_urls_for_early_stop(monkeypatch):
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "SEARXNG_USE_SITE_OPERATORS", False)
    queries_called: list[str] = []

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        queries_called.append(query)
        if len(queries_called) == 1:
            return [
                SearchResult(title="GST Home", url="https://www.gst.gov.in/", snippet="Home", domain="www.gst.gov.in", score=9.0),
                SearchResult(title="Login", url="https://services.gst.gov.in/services/login", snippet="Login", domain="services.gst.gov.in", score=8.0),
                SearchResult(title="SearchTP", url="https://services.gst.gov.in/services/searchtp", snippet="Search", domain="services.gst.gov.in", score=7.0),
                SearchResult(title="Payment", url="https://payment.gst.gov.in/payment/", snippet="Pay", domain="payment.gst.gov.in", score=6.0),
                SearchResult(title="Reg", url="https://reg.gst.gov.in/registration/", snippet="Reg", domain="reg.gst.gov.in", score=5.0),
            ]
        return [
            SearchResult(
                title="E-Invoicing Notification",
                url="https://www.cbic.gov.in/notifications/einvoice-rule48.pdf",
                snippet="Rule 48(4) e-invoicing threshold",
                domain="www.cbic.gov.in",
                score=8.0,
            )
        ]

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Rule 48(4)</h1><p>E-invoicing applies when aggregate turnover exceeds Rs 5 crore.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="einvoicehash",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(source_validator, "validate_url", lambda url, allow_unverified=False: (True, "ok"))
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    state = ResearchState(
        query="Is e-invoicing applicable?",
        search_queries=["e-invoicing GST threshold", "Rule 48(4) CBIC notification"],
        search_tier="official",
    )
    out = await retrieve_evidence_node(state)

    assert len(queries_called) == 2
    assert len(out["evidence_records"]) == 1
    assert out["evidence_records"][0]["url"] == "https://www.cbic.gov.in/notifications/einvoice-rule48.pdf"


@pytest.mark.asyncio
async def test_searxng_site_operators_official_only_per_tier(monkeypatch):
    captured_queries: list[str] = []

    def handler(url, params, headers):
        captured_queries.append(params["q"])
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _FakeAsyncClient(handler, **kwargs))

    # Flag OFF (default): no site: operators on any tier
    adapter_off = SearXNGSearchAdapter(
        base_url="http://localhost:8080",
        use_site_operators=False,
        site_operators_official_only=False,
        cache_ttl_seconds=0,
    )
    await adapter_off.search("Section 16(4) ITC", domains=settings.get_tier_domains("official"))
    await adapter_off.search("Section 16(4) ITC", domains=settings.get_tier_domains("verified_secondary"))
    await adapter_off.search("Section 16(4) ITC", domains=settings.get_tier_domains("unverified_fallback"))
    assert len(captured_queries) == 3
    assert all("site:" not in q for q in captured_queries)

    # Flag ON: site: restriction applied ONLY to official tier; other tiers unchanged
    captured_queries.clear()
    adapter_on = SearXNGSearchAdapter(
        base_url="http://localhost:8080",
        use_site_operators=False,
        site_operators_official_only=True,
        cache_ttl_seconds=0,
    )
    await adapter_on.search("Section 16(4) ITC", domains=settings.get_tier_domains("official"))
    official_queries = list(captured_queries)
    captured_queries.clear()

    await adapter_on.search("Section 16(4) ITC", domains=settings.get_tier_domains("verified_secondary"))
    secondary_queries = list(captured_queries)
    captured_queries.clear()

    await adapter_on.search("Section 16(4) ITC", domains=settings.get_tier_domains("unverified_fallback"))
    fallback_queries = list(captured_queries)

    assert len(official_queries) >= 1 and all("site:" in q for q in official_queries)
    assert secondary_queries == ["Section 16(4) ITC"]
    assert fallback_queries == ["Section 16(4) ITC"]


@pytest.mark.asyncio
async def test_retrieve_evidence_records_uncovered_sections_and_escalates(monkeypatch):
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "searxng")
    monkeypatch.setattr(settings, "SEARXNG_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "MIN_OFFICIAL_SOURCES_SUFFICIENT", 1)

    async def mock_search(self, query, domains=None, max_results=10, time_range=None):
        return [
            SearchResult(
                title="Section 16 CGST Act",
                url="https://taxinformation.cbic.gov.in/sec16.html",
                snippet="Section 16(4) time limit",
                domain="taxinformation.cbic.gov.in",
                score=8.0,
            )
        ]

    async def mock_fetch(url: str, allow_unverified: bool = False):
        return FetchedDocument(
            url=url,
            content=b"<html><body><h1>Section 16(4)</h1><p>Section 16(4) of the CGST Act specifies 30th November as the ITC time limit for invoices and debit notes.</p></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="sec16hash",
            file_path="",
        )

    monkeypatch.setattr(SearXNGSearchAdapter, "search", mock_search)
    monkeypatch.setattr(source_validator, "validate_url", lambda url, allow_unverified=False: (True, "ok"))
    monkeypatch.setattr(safe_fetcher, "fetch", mock_fetch)

    state = ResearchState(
        query="Explain Section 16(4) and Rule 36(4) ITC rules",
        research_plan={"target_sections": ["Section 16(4)", "Rule 36(4)"]},
        search_queries=["Section 16(4) Rule 36(4) ITC"],
        search_tier="official",
        retry_count=0,
    )
    out = await retrieve_evidence_node(state)
    assert out["should_refine_search"] is True
    assert out["search_tier"] == "verified_secondary"
    assert out["retry_count"] == 1
    assert "Rule 36(4)" in (out["search_feedback"] or "")
    assert out["execution_trace"][-1]["summary"]["uncovered_sections"] == ["Rule 36(4)"]
