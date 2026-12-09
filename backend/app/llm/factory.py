from __future__ import annotations

import base64
import logging
import re
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from backend.app.core.config import settings

logger = logging.getLogger(__name__)


class LLMNotConfiguredError(Exception):
    """Raised when the LLM inference endpoint is required but has not been configured."""


class LLMFactory:
    """Configurable factory for OpenAI-compatible local/remote LLM endpoints.

    Supports vLLM, Ollama, llama.cpp, DeepInfra, and any OpenAI-compatible server.
    Supports Bearer authentication, HTTP Basic authentication, and optional RESEARCH_LLM_* overrides.
    """

    def __init__(
        self,
        override_settings: dict[str, Any] | None = None,
        use_research_settings: bool = False,
    ):
        self.settings = override_settings or {}
        self.use_research_settings = use_research_settings

    def _get_setting(self, key: str, default: Any = None) -> Any:
        if key in self.settings:
            return self.settings[key]
        if self.use_research_settings:
            research_val = getattr(settings, f"RESEARCH_{key}", None)
            if isinstance(research_val, str):
                if research_val.strip():
                    return research_val
            elif research_val is not None:
                return research_val
        return getattr(settings, key, default)

    @property
    def raw_base_url(self) -> str | None:
        return self._get_setting("LLM_BASE_URL")

    @property
    def basic_auth_credentials(self) -> tuple[str | None, str | None]:
        """Resolves basic auth username and password from URL or settings."""
        raw = self.raw_base_url
        if raw and "@" in raw:
            try:
                parsed = urlparse(raw)
                if parsed.username and parsed.password:
                    return parsed.username, parsed.password
            except Exception:
                pass

        if "LLM_BASE_URL" in self.settings:
            user = self.settings.get("LLM_BASIC_AUTH_USERNAME")
            pwd = self.settings.get("LLM_BASIC_AUTH_PASSWORD")
        else:
            user = self._get_setting("LLM_BASIC_AUTH_USERNAME")
            pwd = self._get_setting("LLM_BASIC_AUTH_PASSWORD")

        if user and pwd:
            return user.strip(), pwd.strip()

        return None, None

    @property
    def base_url(self) -> str | None:
        """Returns the clean base URL without basic auth credentials embedded."""
        raw = self.raw_base_url
        if not raw:
            return None

        if "@" in raw:
            try:
                parsed = urlparse(raw)
                if parsed.username:
                    host_part = parsed.hostname or ""
                    if parsed.port:
                        host_part = f"{host_part}:{parsed.port}"
                    clean = parsed._replace(netloc=host_part)
                    return urlunparse(clean)
            except Exception:
                pass

        return raw

    @property
    def api_key(self) -> str:
        key = self._get_setting("LLM_API_KEY")
        return key if key and key.strip() else "none"

    @property
    def model_name(self) -> str:
        model = self._get_setting("LLM_MODEL")
        return model if model and model.strip() else "default"

    @property
    def temperature(self) -> float:
        val = self._get_setting("LLM_TEMPERATURE", 0.0)
        return float(val if val is not None else settings.LLM_TEMPERATURE)

    @property
    def timeout(self) -> int:
        val = self._get_setting("LLM_TIMEOUT", 180)
        return int(val if val is not None else settings.LLM_TIMEOUT)

    @property
    def max_retries(self) -> int:
        val = self._get_setting("LLM_MAX_RETRIES", 2)
        return int(val if val is not None else settings.LLM_MAX_RETRIES)

    @property
    def max_tokens(self) -> int | None:
        val = self._get_setting("LLM_MAX_TOKENS")
        return int(val) if val is not None else None

    @property
    def reasoning_effort(self) -> str | None:
        val = self._get_setting("LLM_REASONING_EFFORT")
        if isinstance(val, str) and val.strip():
            return val.strip()
        return None

    def is_configured(self) -> bool:
        """Returns True if an LLM base URL is present."""
        return bool(self.base_url and self.base_url.strip())

    def get_default_headers(self) -> dict[str, str]:
        """Constructs request headers including ngrok bypass and optional HTTP Basic Auth."""
        headers: dict[str, str] = {
            "User-Agent": "GST-Practice-Copilot/1.0",
            "ngrok-skip-browser-warning": "true",
        }

        user, pwd = self.basic_auth_credentials
        if user and pwd:
            token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"

        return headers

    async def health_check(self) -> tuple[bool, str]:
        """Checks whether the configured LLM endpoint is reachable and responsive using a fast /models lookup."""
        if not self.is_configured():
            return False, "Inference endpoint is not configured (LLM_BASE_URL is empty)."

        try:
            url = f"{self.base_url.rstrip('/')}/models"
            headers = self.get_default_headers()
            if self.api_key and "Authorization" not in headers:
                headers["Authorization"] = f"Bearer {self.api_key}"

            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code in (200, 404):
                    return True, f"LLM endpoint reachable. Model: {self.model_name}"
                return False, f"LLM endpoint responded with HTTP {resp.status_code}"
        except Exception as e:
            return False, f"LLM health check failed: {e!s}"

    def get_chat_model(
        self,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> BaseChatModel:
        """Returns an instance of ChatOpenAI pointed at the configured OpenAI-compatible endpoint."""
        if not self.is_configured():
            raise LLMNotConfiguredError(
                "Local LLM Inference Endpoint is not configured.\n\n"
                "To configure your local LLM, edit your `.env` file:\n"
                "  LLM_BASE_URL=http://localhost:11434/v1  # (e.g. for Ollama)\n"
                "  LLM_MODEL=qwen2.5:14b                 # (or your downloaded model name)\n"
                "  LLM_API_KEY=none                      # (if authentication is not required)\n"
            )

        effective_max_tokens = max_tokens if max_tokens is not None else self.max_tokens
        effective_reasoning = (
            reasoning_effort.strip()
            if isinstance(reasoning_effort, str)
            else self.reasoning_effort
        )

        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "api_key": self.api_key,
            "model": self.model_name,
            "temperature": self.temperature,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            "default_headers": self.get_default_headers(),
        }
        if effective_reasoning:
            kwargs["reasoning_effort"] = effective_reasoning
        if effective_max_tokens is not None:
            kwargs["max_tokens"] = effective_max_tokens

        return ChatOpenAI(**kwargs)


async def invoke_llm_with_meta(llm: Any, messages: list[Any]) -> tuple[str, str | None]:
    """Invokes streaming/non-streaming LLM and returns (visible_text, finish_reason)."""
    finish_reason: str | None = None
    if hasattr(llm, "astream"):
        parts: list[str] = []
        saw_reasoning = False
        async for chunk in llm.astream(messages):
            extra = getattr(chunk, "additional_kwargs", None) or {}
            resp_meta = getattr(chunk, "response_metadata", None) or {}
            chunk_finish = (
                resp_meta.get("finish_reason")
                or resp_meta.get("stop_reason")
                or resp_meta.get("done_reason")
                or extra.get("finish_reason")
            )
            if isinstance(chunk_finish, str) and chunk_finish.strip():
                finish_reason = chunk_finish.strip()
            if extra.get("reasoning_content") or extra.get("reasoning"):
                saw_reasoning = True
            content = getattr(chunk, "content", chunk)
            if isinstance(content, str) and content:
                parts.append(content)
            elif isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
        result = "".join(parts)
        if not result.strip() and saw_reasoning:
            logger.warning(
                "LLM stream produced reasoning tokens only and empty visible content (likely hit max_tokens)."
            )
        return result, finish_reason

    response = await llm.ainvoke(messages)
    resp_meta = getattr(response, "response_metadata", None) or {}
    raw_finish = resp_meta.get("finish_reason") or resp_meta.get("stop_reason") or resp_meta.get("done_reason")
    if isinstance(raw_finish, str) and raw_finish.strip():
        finish_reason = raw_finish.strip()
    content = getattr(response, "content", response)
    return (content if isinstance(content, str) else str(content)), finish_reason


async def invoke_llm_with_streaming(llm: Any, messages: list[Any]) -> str:
    """Streams tokens when supported by the model to keep remote HTTP sockets alive, falling back to ainvoke."""
    text, _ = await invoke_llm_with_meta(llm, messages)
    return text


_LEGACY_QWEN3_MODEL_RE = re.compile(r"(?:^|[/:-])qwen3(?:$|[:/-])")


def apply_qwen3_no_think_prefix(prompt: str, model_name: str | None) -> str:
    """Prepends /no_think only for legacy Qwen3 models (excluding Qwen3.5+/3.8+ variants)."""
    name = (model_name or "").strip().lower()
    if _LEGACY_QWEN3_MODEL_RE.search(name):
        return f"/no_think\n{prompt}"
    return prompt


# Global factory instances
llm_factory = LLMFactory()
research_llm_factory = LLMFactory(use_research_settings=True)
