from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.chat import router as chat_router
from backend.app.api.conversations import router as conversations_router
from backend.app.api.knowledge import router as knowledge_router
from backend.app.api.research import router as research_router
from backend.app.core.config import settings
from backend.app.core.logging_utils import configure_correlated_logging
from backend.app.knowledge.db import knowledge_db
from backend.app.llm.factory import llm_factory, research_llm_factory
from backend.app.schemas.api import ConfigStatusResponse
from backend.app.tools.search.searxng_adapter import SearXNGSearchAdapter

# Configure correlated logging
configure_correlated_logging(settings.LOG_LEVEL)
logger = logging.getLogger("gst_practice_copilot")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if knowledge_db.is_configured:
        try:
            await knowledge_db.open()
        except Exception as exc:
            logger.warning("Knowledge PostgreSQL startup check degraded: %s", exc)
    try:
        yield
    finally:
        await knowledge_db.close()


app = FastAPI(
    title=settings.APP_NAME,
    description="Backend API for Indian GST Practice Copilot & Legal Research Engine",
    version="1.2.0",
    lifespan=lifespan,
)

# CORS Middleware (Localhost-first)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Permits local Streamlit connection
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API Routers under /api/v1
api_v1_prefix = "/api/v1"
app.include_router(chat_router, prefix=api_v1_prefix)
app.include_router(conversations_router, prefix=api_v1_prefix)
app.include_router(research_router, prefix=api_v1_prefix)
app.include_router(knowledge_router, prefix=api_v1_prefix)


async def _check_search_health() -> tuple[bool, str]:
    """Evaluates search provider readiness and reachability."""
    if settings.SEARCH_PROVIDER == "mock":
        return True, "Mock search adapter active"
    if settings.SEARCH_PROVIDER == "searxng":
        if not settings.is_search_configured:
            return False, "SearXNG base URL is not configured."
        return await SearXNGSearchAdapter().health_check()
    return False, f"Unsupported search provider: {settings.SEARCH_PROVIDER}"


@app.get("/api/v1/health")
async def health_check() -> dict:
    """Basic health check endpoint."""
    llm_ok, llm_msg = await llm_factory.health_check() if llm_factory.is_configured() else (False, "LLM Not Configured")
    if (
        research_llm_factory.base_url != llm_factory.base_url
        or research_llm_factory.basic_auth_credentials != llm_factory.basic_auth_credentials
    ):
        r_llm_ok, r_llm_msg = (
            await research_llm_factory.health_check()
            if research_llm_factory.is_configured()
            else (False, "Research LLM Not Configured")
        )
    else:
        r_llm_ok, r_llm_msg = llm_ok, f"LLM endpoint reachable. Model: {research_llm_factory.model_name}" if llm_ok else llm_msg

    search_ok, search_msg = await _check_search_health()
    kg_ok, kg_msg = await knowledge_db.health_check() if knowledge_db.is_configured else (False, "Local hybrid corpus disabled")
    if settings.is_search_configured and not search_ok:
        logger.warning(f"Health check degraded - search unavailable: {search_msg}")
    if llm_factory.is_configured() and not llm_ok:
        logger.warning(f"Health check degraded - LLM unavailable: {llm_msg}")

    return {
        "status": "healthy",
        "app_name": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "timestamp": datetime.now(UTC).isoformat(),
        "llm_status": {
            "configured": llm_factory.is_configured(),
            "reachable": llm_ok,
            "model": llm_factory.model_name,
            "message": llm_msg,
        },
        "research_llm_status": {
            "configured": research_llm_factory.is_configured(),
            "reachable": r_llm_ok,
            "model": research_llm_factory.model_name,
            "message": r_llm_msg,
        },
        "search_status": {
            "configured": settings.is_search_configured,
            "reachable": search_ok,
            "provider": settings.SEARCH_PROVIDER,
            "base_url": settings.SEARXNG_BASE_URL if settings.SEARCH_PROVIDER == "searxng" else None,
            "allow_unverified_fallback": settings.ALLOW_UNVERIFIED_FALLBACK,
            "message": search_msg,
        },
        "knowledge_db_status": {
            "enabled": settings.ENABLE_LOCAL_HYBRID_CORPUS,
            "reachable": kg_ok,
            "message": kg_msg,
        },
    }


@app.get("/api/v1/config/status", response_model=ConfigStatusResponse)
async def config_status() -> ConfigStatusResponse:
    """Detailed configuration readiness status for frontend display."""
    data_writable = False
    try:
        test_file = settings.root_data_dir / ".write_test"
        test_file.touch()
        test_file.unlink()
        data_writable = True
    except Exception:
        data_writable = False

    search_ok, search_msg = await _check_search_health()
    if settings.is_search_configured and not search_ok:
        logger.warning(f"Config status degraded - search unavailable: {search_msg}")

    return ConfigStatusResponse(
        app_name=settings.APP_NAME,
        app_env=settings.APP_ENV,
        llm_configured=llm_factory.is_configured(),
        llm_base_url=llm_factory.base_url,
        llm_model=llm_factory.model_name if llm_factory.is_configured() else None,
        research_llm_base_url=research_llm_factory.base_url,
        research_llm_model=research_llm_factory.model_name if research_llm_factory.is_configured() else None,
        search_configured=settings.is_search_configured,
        search_provider=settings.SEARCH_PROVIDER,
        search_reachable=search_ok,
        search_base_url=settings.SEARXNG_BASE_URL if settings.SEARCH_PROVIDER == "searxng" else None,
        search_fallback_engines=settings.SEARXNG_FALLBACK_ENGINES if settings.SEARCH_PROVIDER == "searxng" else None,
        search_cache_ttl_seconds=settings.SEARCH_CACHE_TTL_SECONDS,
        source_cache_ttl_seconds=settings.SOURCE_CACHE_TTL_SECONDS,
        search_status_message=search_msg,
        official_domains_count=len(settings.official_domains),
        verified_secondary_domains_count=len(settings.verified_secondary_domains),
        allow_unverified_fallback=settings.ALLOW_UNVERIFIED_FALLBACK,
        search_use_site_operators=settings.SEARXNG_USE_SITE_OPERATORS,
        data_dir_writable=data_writable,
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception at {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred.", "error": str(exc)},
    )
