"""Resolve the LLM configuration for an org: enabled org ``llm`` integration → platform default → disabled."""

from __future__ import annotations

from collections.abc import Callable

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.modules.admin.models import Integration
from app.modules.ai.providers.base import LLMConfig, LLMProvider
from app.modules.ai.providers.http_providers import (
    AnthropicProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)

PROVIDERS: dict[str, type] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "openai_compatible": OpenAICompatibleProvider,
}
# Test hook: maps provider name → factory. Never populated outside tests/evaluation fakes.
OVERRIDES: dict[str, Callable[[LLMConfig], LLMProvider]] = {}


async def resolve_config(db: AsyncSession, org_id) -> LLMConfig:  # type: ignore[no-untyped-def]
    s = get_settings()
    integ = (
        (
            await db.execute(
                select(Integration)
                .where(Integration.org_id == org_id, Integration.kind == "llm", Integration.enabled.is_(True))
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if integ is not None:
        c = integ.config
        return LLMConfig(
            provider=str(c.get("provider", "none")),
            model=str(c.get("model", "")),
            api_key=decrypt_secret(integ.secret_encrypted),
            base_url=c.get("base_url") or None,
            timeout_seconds=float(c.get("timeout_seconds", s.llm_timeout_seconds)),
            max_retries=int(c.get("max_retries", s.llm_max_retries)),
            max_output_tokens=int(c.get("max_output_tokens", s.llm_max_output_tokens)),
            price_per_1k_input_usd=float(c.get("price_per_1k_input", s.llm_price_per_1k_input_usd)),
            price_per_1k_output_usd=float(c.get("price_per_1k_output", s.llm_price_per_1k_output_usd)),
            source="integration",
        )
    if s.allow_platform_defaults and s.llm_provider != "none":
        return LLMConfig(
            provider=s.llm_provider,
            model=s.llm_model,
            api_key=s.llm_api_key.get_secret_value() if s.llm_api_key else None,
            base_url=s.llm_base_url,
            timeout_seconds=s.llm_timeout_seconds,
            max_retries=s.llm_max_retries,
            max_output_tokens=s.llm_max_output_tokens,
            price_per_1k_input_usd=s.llm_price_per_1k_input_usd,
            price_per_1k_output_usd=s.llm_price_per_1k_output_usd,
            source="platform_default",
        )
    return LLMConfig(provider="none")


def build(config: LLMConfig, transport: httpx.AsyncBaseTransport | None = None) -> LLMProvider:
    if config.provider in OVERRIDES:
        return OVERRIDES[config.provider](config)
    cls = PROVIDERS.get(config.provider)
    if cls is None:
        raise ValueError(f"Unknown LLM provider {config.provider!r}")
    return cls(config, transport)  # type: ignore[no-any-return]
