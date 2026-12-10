"""Anthropic Messages API, OpenAI Chat Completions and OpenAI-compatible (Ollama, vLLM, LiteLLM) adapters."""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx

from app.core.http import ensure_safe_target
from app.modules.ai.providers.base import LLMConfig, LLMResult, ProviderError

RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}


class _HTTPProvider:
    def __init__(self, config: LLMConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.config = config
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(config.timeout_seconds, connect=10.0), transport=transport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _post(
        self, url: str, headers: dict[str, str], body: dict[str, Any]
    ) -> tuple[dict[str, Any], int]:
        attempts = self.config.max_retries + 1
        last: ProviderError | None = None
        for attempt in range(1, attempts + 1):
            try:
                resp = await self._client.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = ProviderError(
                    f"{self.config.provider} transport error: {type(exc).__name__}", retryable=True
                )
            else:
                if resp.status_code < 300:
                    try:
                        return resp.json(), attempt
                    except ValueError as exc:
                        raise ProviderError("Provider returned non-JSON response") from exc
                detail = resp.text[:300]
                last = ProviderError(
                    f"{self.config.provider} HTTP {resp.status_code}: {detail}",
                    retryable=resp.status_code in RETRYABLE,
                    status=resp.status_code,
                )
                if not last.retryable:
                    raise last
            if attempt < attempts:
                await asyncio.sleep(min(8.0, 0.5 * 2 ** (attempt - 1)) + random.uniform(0, 0.3))
        assert last is not None
        raise last


class AnthropicProvider(_HTTPProvider):
    async def complete(self, system: str, user: str, *, max_tokens: int) -> LLMResult:
        base = (self.config.base_url or "https://api.anthropic.com").rstrip("/")
        await ensure_safe_target(base)
        if not self.config.api_key:
            raise ProviderError("Anthropic API key is not configured")
        data, attempts = await self._post(
            f"{base}/v1/messages",
            {
                "x-api-key": self.config.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            {
                "model": self.config.model,
                "max_tokens": max_tokens,
                "system": system,
                "temperature": 0,
                "messages": [{"role": "user", "content": user}],
            },
        )
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResult(
            text,
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
            attempts,
            data.get("stop_reason"),
        )


class OpenAIProvider(_HTTPProvider):
    default_base = "https://api.openai.com/v1"

    async def complete(self, system: str, user: str, *, max_tokens: int) -> LLMResult:
        base = (self.config.base_url or self.default_base).rstrip("/")
        await ensure_safe_target(base)
        headers = {"content-type": "application/json"}
        if self.config.api_key:
            headers["authorization"] = f"Bearer {self.config.api_key}"
        elif self.config.provider == "openai":
            raise ProviderError("OpenAI API key is not configured")
        body: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": max_tokens,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
        }
        data, attempts = await self._post(f"{base}/chat/completions", headers, body)
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage", {})
        return LLMResult(
            str((choice.get("message") or {}).get("content") or ""),
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            attempts,
            choice.get("finish_reason"),
        )


class OpenAICompatibleProvider(OpenAIProvider):
    async def complete(self, system: str, user: str, *, max_tokens: int) -> LLMResult:
        if not self.config.base_url:
            raise ProviderError("openai_compatible requires a base URL (e.g. http://ollama:11434/v1)")
        return await super().complete(system, user, max_tokens=max_tokens)
