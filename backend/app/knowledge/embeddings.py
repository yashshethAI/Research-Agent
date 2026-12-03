from __future__ import annotations

import base64
import logging
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx

from backend.app.core.config import settings

logger = logging.getLogger(__name__)


class EmbeddingClient:
    """Async OpenAI-compatible /v1/embeddings client with HTTP Basic & Bearer auth support."""

    def __init__(self, override_settings: dict[str, Any] | None = None) -> None:
        self.settings = override_settings or {}

    def _get(self, key: str, default: Any = None) -> Any:
        if key in self.settings:
            return self.settings[key]
        return getattr(settings, key, default)

    @property
    def raw_base_url(self) -> str | None:
        val = self._get("EMBEDDING_BASE_URL")
        return val.strip() if isinstance(val, str) and val.strip() else None

    @property
    def is_configured(self) -> bool:
        return bool(self.raw_base_url)

    @property
    def model_name(self) -> str:
        val = self._get("EMBEDDING_MODEL", "nomic-embed-text")
        return val.strip() if isinstance(val, str) and val.strip() else "nomic-embed-text"

    @property
    def dimensions(self) -> int:
        return int(self._get("EMBEDDING_DIMENSIONS", 768))

    @property
    def timeout(self) -> int:
        return int(self._get("EMBEDDING_TIMEOUT", 30))

    @property
    def batch_size(self) -> int:
        return max(1, int(self._get("EMBEDDING_BATCH_SIZE", 16)))

    @property
    def basic_auth_credentials(self) -> tuple[str | None, str | None]:
        raw = self.raw_base_url
        if raw and "@" in raw:
            try:
                parsed = urlparse(raw)
                if parsed.username and parsed.password:
                    return parsed.username, parsed.password
            except Exception:
                pass
        user = self._get("EMBEDDING_BASIC_AUTH_USERNAME")
        pwd = self._get("EMBEDDING_BASIC_AUTH_PASSWORD")
        if user and pwd:
            return str(user).strip(), str(pwd).strip()
        return None, None

    @property
    def endpoint_url(self) -> str | None:
        raw = self.raw_base_url
        if not raw:
            return None
        clean = raw
        if "@" in raw:
            try:
                parsed = urlparse(raw)
                if parsed.username:
                    host_part = parsed.hostname or ""
                    if parsed.port:
                        host_part = f"{host_part}:{parsed.port}"
                    clean = urlunparse(parsed._replace(netloc=host_part))
            except Exception:
                pass
        clean = clean.rstrip("/")
        if clean.endswith("/embeddings"):
            return clean
        if clean.endswith("/v1"):
            return f"{clean}/embeddings"
        return f"{clean}/v1/embeddings"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = self._get("EMBEDDING_API_KEY")
        user, pwd = self.basic_auth_credentials
        if user and pwd:
            token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        elif api_key and str(api_key).strip():
            headers["Authorization"] = f"Bearer {str(api_key).strip()}"
        return headers

    async def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
        """Generates embeddings in batches; returns None if unconfigured or transport fails."""
        url = self.endpoint_url
        if not url or not texts:
            return None

        vectors: list[list[float]] = []
        headers = self._headers()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for i in range(0, len(texts), self.batch_size):
                batch = [t[:8000] if t else " " for t in texts[i : i + self.batch_size]]
                payload: dict[str, Any] = {
                    "model": self.model_name,
                    "input": batch,
                }
                try:
                    resp = await client.post(url, json=payload, headers=headers)
                    resp.raise_for_status()
                    data = resp.json()
                    items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                    if len(items) != len(batch):
                        logger.warning("Embedding API returned %s vectors for %s inputs", len(items), len(batch))
                        return None
                    for item in items:
                        vec = item.get("embedding") or []
                        if len(vec) != self.dimensions:
                            logger.warning(
                                "Embedding dimension mismatch: expected %s, got %s",
                                self.dimensions,
                                len(vec),
                            )
                            return None
                        vectors.append([float(x) for x in vec])
                except Exception as exc:
                    logger.warning("Embedding request failed (%s); falling back to lexical search", exc)
                    return None
        return vectors

    async def embed_query(self, query: str) -> list[float] | None:
        res = await self.embed_texts([query])
        return res[0] if res else None


embedding_client = EmbeddingClient()
