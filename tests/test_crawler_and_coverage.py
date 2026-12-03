from __future__ import annotations

import pymupdf
import pytest
from starlette.testclient import TestClient

from backend.app.knowledge.coverage import coverage_auditor
from backend.app.knowledge.db import knowledge_db
from backend.app.knowledge.sync_pipeline import CorpusSyncPipeline, infer_doc_type_hint
from backend.app.main import app
from backend.app.tools.fetcher import FetchedDocument, safe_fetcher
from backend.app.tools.html_parser import HTMLParser

client = TestClient(app)


def test_html_parser_extract_links_resolves_and_filters_assets():
    html = """
    <html><body>
      <nav><a href="/docs/cgst-act.pdf">CGST Act PDF</a></nav>
      <a href="notifications/notif-17-2024.pdf#page=2">Notification 17/2024</a>
      <a href="https://taxinformation.cbic.gov.in/circular-237.html">Circular 237</a>
      <a href="mailto:help@cbic.gov.in">Email</a>
      <a href="javascript:void(0)">JS</a>
      <a href="/static/logo.png">Logo</a>
    </body></html>
    """
    links = HTMLParser.extract_links(html, "https://www.cbic.gov.in/gst/index.html")
    urls = [item["url"] for item in links]
    assert "https://www.cbic.gov.in/docs/cgst-act.pdf" in urls
    assert "https://www.cbic.gov.in/gst/notifications/notif-17-2024.pdf" in urls
    assert "https://taxinformation.cbic.gov.in/circular-237.html" in urls
    assert all("mailto:" not in u and "javascript:" not in u and not u.endswith(".png") for u in urls)


def test_infer_doc_type_hint_and_official_lock():
    pipeline = CorpusSyncPipeline()
    assert infer_doc_type_hint("https://cbic.gov.in/notif-11-2017-ct-rate.pdf") == "rate_notification"
    assert infer_doc_type_hint("https://cbic.gov.in/circular-237.pdf") == "circular"
    assert infer_doc_type_hint("https://gstat.gov.in/order-12.pdf") == "case_law"
    # Unofficial / secondary domains and portal noise paths must never be crawled by official pipeline
    assert pipeline.is_official_crawl_url("https://www.taxmann.com/post/blog") is False
    assert pipeline.is_official_crawl_url("https://www.cbic.gov.in/services/login") is False
    assert pipeline.is_official_crawl_url("https://taxinformation.cbic.gov.in/feedback") is False
    assert pipeline.is_official_crawl_url("https://www.ux4g.gov.in/resources/accessibility-widget") is False


@pytest.mark.asyncio
async def test_sync_url_handles_spa_and_scanned_pdf_needs_ocr(monkeypatch):
    pipeline = CorpusSyncPipeline()
    recorded_statuses: list[tuple[str, str]] = []
    ingested_calls: list[dict] = []

    async def fake_record(url, status, **kwargs):
        recorded_statuses.append((url, status))

    async def fake_ingest(**kwargs):
        ingested_calls.append(kwargs)
        return {"status": "ingested", "doc_id": "d1", "chunks": 2}

    monkeypatch.setattr(pipeline, "_record_crawl_status", fake_record)
    monkeypatch.setattr(pipeline, "ingest_document", fake_ingest)
    monkeypatch.setattr(pipeline._official_validator, "validate_url", lambda u, allow_unverified=False: ("cbic.gov.in" in u, "ok"))

    # 1. Build an image-only / empty PDF -> must record needs_ocr and skip ingestion
    doc = pymupdf.open()
    doc.new_page()
    empty_pdf_bytes = doc.tobytes()
    doc.close()

    async def fake_fetch(url, allow_unverified=False):
        if url.endswith(".pdf"):
            return FetchedDocument(
                url=url,
                content=empty_pdf_bytes,
                content_type="application/pdf",
                status_code=200,
                sha256_hash="pdfhash",
                file_path="tmp.pdf",
            )
        return FetchedDocument(
            url=url,
            content=b"<html><body><app-root></app-root></body></html>",
            content_type="text/html",
            status_code=200,
            sha256_hash="spahash",
            file_path="spa.html",
        )

    async def fake_spa_render(url):
        rendered = (
            "<html><head><title>CGST Act Section 16</title></head><body><main>"
            "<h1>Section 16 Eligibility for Input Tax Credit</h1>"
            "<p>" + ("Every registered person shall be entitled to take credit of input tax charged on supply. " * 6) + "</p>"
            "<a href='/docs/notif-17-2024.pdf'>Notification 17/2024</a>"
            "<a href='https://evil-blog.example.com/spam.html'>External</a>"
            "</main></body></html>"
        ).encode("utf-8")
        return (
            FetchedDocument(
                url=url,
                content=rendered,
                content_type="text/html",
                status_code=200,
                sha256_hash="renderedhash",
                file_path="rendered.html",
            ),
            ["https://taxinformation.cbic.gov.in/api/circular-237.pdf"],
        )

    monkeypatch.setattr(safe_fetcher, "fetch", fake_fetch)
    monkeypatch.setattr(safe_fetcher, "fetch_rendered_with_assets", fake_spa_render)

    pdf_res = await pipeline.sync_url("https://taxinformation.cbic.gov.in/scanned.pdf")
    assert pdf_res["status"] == "needs_ocr"
    assert not ingested_calls

    spa_res = await pipeline.sync_url("https://taxinformation.cbic.gov.in/sec16", discover_links=True)
    assert spa_res["status"] == "ingested"
    assert len(ingested_calls) == 1
    child_urls = [c["url"] for c in spa_res["discovered_links"]]
    assert "https://taxinformation.cbic.gov.in/docs/notif-17-2024.pdf" in child_urls
    assert "https://taxinformation.cbic.gov.in/api/circular-237.pdf" in child_urls
    assert all("evil-blog.example.com" not in u for u in child_urls)


@pytest.mark.asyncio
async def test_crawl_official_sources_respects_depth_and_rejects_soft_404(monkeypatch):
    pipeline = CorpusSyncPipeline()

    async def fake_open():
        return None

    async def fake_sync_url(url, **kwargs):
        if url.endswith("index.html"):
            return {
                "status": "index_only",
                "url": url,
                "discovered_links": [
                    {"url": "https://www.cbic.gov.in/circ-1.pdf", "doc_type_hint": "circular"},
                    {"url": "https://www.cbic.gov.in/missing.html", "doc_type_hint": "circular"},
                ],
            }
        if url.endswith("missing.html"):
            return {"status": "soft_404", "url": url, "discovered_links": []}
        return {"status": "ingested", "url": url, "chunks": 3, "discovered_links": []}

    monkeypatch.setattr(knowledge_db, "open", fake_open)
    monkeypatch.setattr(pipeline, "sync_url", fake_sync_url)

    progress_events: list[tuple[int, str]] = []
    summary = await pipeline.crawl_official_sources(
        seed_urls=[("https://www.cbic.gov.in/index.html", "circular")],
        max_depth=1,
        max_pages=10,
        delay_seconds=0.0,
        skip_existing=False,
        progress_callback=lambda done, total, qlen, res: progress_events.append((done, res.get("status", ""))),
    )
    assert summary["processed"] == 3
    assert summary["counts"]["index_only"] == 1
    assert summary["counts"]["ingested"] == 1
    assert summary["counts"]["soft_404"] == 1
    assert len(progress_events) == 3


def test_knowledge_coverage_endpoint(monkeypatch):
    async def mock_audit():
        return {
            "reachable": True,
            "sections": {"expected": 30, "covered_count": 28, "coverage_pct": 93.3, "missing": ["Section 74A"]},
            "rules": {"expected": 13, "covered_count": 13, "coverage_pct": 100.0, "missing": []},
            "flagship_notifications": {"expected": 6, "covered_count": 6, "coverage_pct": 100.0, "missing": []},
            "vectors": {"chunks": 120, "embedded_chunks": 120, "completeness_pct": 100.0},
            "crawl_status": {"ingested": 10, "needs_ocr": 1},
        }

    monkeypatch.setattr(coverage_auditor, "audit", mock_audit)
    resp = client.get("/api/v1/knowledge/coverage")
    assert resp.status_code == 200
    data = resp.json()
    assert data["sections"]["coverage_pct"] == 93.3
    assert data["crawl_status"]["needs_ocr"] == 1


@pytest.mark.asyncio
async def test_safe_fetcher_caches_relaxed_tls_host(monkeypatch, tmp_path):
    import httpx

    from backend.app.storage.source_cache import SourceCacheStorage
    from backend.app.tools.fetcher import SafeFetcher

    fetcher = SafeFetcher(cache_storage=SourceCacheStorage(storage_dir=tmp_path))
    verify_flags: list[bool] = []

    class _DummyClient:
        def __init__(self, verify=True, **kwargs):
            self._verify = verify

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            verify_flags.append(bool(self._verify))
            if self._verify:
                raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate")
            return httpx.Response(200, content=b"<html>ok</html>", headers={"content-type": "text/html"})

    monkeypatch.setattr("backend.app.tools.fetcher.httpx.AsyncClient", _DummyClient)
    monkeypatch.setattr("backend.app.tools.fetcher.source_validator.assert_valid_url", lambda *a, **kw: None)

    await fetcher.fetch("https://taxinformation.cbic.gov.in/page-1")
    await fetcher.fetch("https://taxinformation.cbic.gov.in/page-2")
    # 1st URL fails strict once then retries relaxed (True, False); 2nd URL skips strict handshake (False)
    assert verify_flags == [True, False, False]
