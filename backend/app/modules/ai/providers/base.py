"""Provider-independent LLM adapter interface. Providers are plain HTTP clients (no tool calling)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class LLMConfig:
    provider: str  # none | anthropic | openai | openai_compatible | fake
    model: str = ""
    api_key: str | None = None
    base_url: str | None = None
    timeout_seconds: float = 60.0
    max_retries: int = 2
    max_output_tokens: int = 2000
    price_per_1k_input_usd: float = 0.0
    price_per_1k_output_usd: float = 0.0
    source: str = "not_configured"  # integration | platform_default | not_configured

    @property
    def enabled(self) -> bool:
        return self.provider != "none" and bool(self.model)


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1
    raw_stop_reason: str | None = None
    extra: dict[str, object] = field(default_factory=dict)


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class LLMProvider(Protocol):
    config: LLMConfig

    async def complete(self, system: str, user: str, *, max_tokens: int) -> LLMResult: ...

    async def aclose(self) -> None: ...
