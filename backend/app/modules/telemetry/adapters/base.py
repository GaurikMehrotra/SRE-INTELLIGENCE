from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import UpstreamUnavailable, ValidationFailed
from app.core.http import ensure_safe_target, request_with_retries
from app.core.metrics import TELEMETRY_QUERIES


@dataclass
class BackendConfig:
    kind: str  # prometheus | loki | tempo
    base_url: str | None
    source: str  # integration | platform_default | not_configured
    headers: dict[str, str] = field(default_factory=dict)
    auth: tuple[str, str] | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url)


class BaseAdapter:
    kind = "upstream"

    def __init__(self, cfg: BackendConfig, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self._client = client

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            timeout = get_settings().telemetry_timeout_seconds
            self._client = httpx.AsyncClient(
                base_url=self.cfg.base_url or "",
                timeout=httpx.Timeout(timeout, connect=3.0),
                headers=self.cfg.headers,
                auth=self.cfg.auth,
                follow_redirects=False,
            )
        return self._client

    async def _check_target(self) -> None:
        """SSRF guard: the configured base URL (possibly organisation-supplied) must be a safe target."""
        if not getattr(self, "_target_checked", False):
            try:
                await ensure_safe_target(self.cfg.base_url or "")
            except ValidationFailed as exc:
                # Surface as an unavailable backend so correlation records a gap instead of failing.
                raise UpstreamUnavailable(
                    f"{self.kind} URL is not an allowed target: {exc.message}",
                    code="target_not_allowed",
                    details={"backend": self.kind},
                ) from exc
            self._target_checked = True

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.cfg.configured:
            raise UpstreamUnavailable(
                f"{self.kind} is not configured",
                code="backend_not_configured",
                details={"backend": self.kind},
            )
        await self._check_target()
        start = time.perf_counter()
        try:
            resp = await request_with_retries(self.client(), "GET", path, params=params, backend=self.kind)
        except UpstreamUnavailable:
            TELEMETRY_QUERIES.labels(self.kind, "unavailable").inc()
            raise
        if resp.status_code == 404:
            TELEMETRY_QUERIES.labels(self.kind, "not_found").inc()
            return None
        if resp.status_code >= 400:
            TELEMETRY_QUERIES.labels(self.kind, "error").inc()
            raise UpstreamUnavailable(
                f"{self.kind} rejected the query (HTTP {resp.status_code})",
                details={"backend": self.kind, "status": resp.status_code, "body": resp.text[:300]},
            )
        TELEMETRY_QUERIES.labels(self.kind, "ok").inc()
        _ = time.perf_counter() - start
        return resp.json()

    async def ping(self, path: str) -> float:
        await self._check_target()
        start = time.perf_counter()
        resp = await request_with_retries(self.client(), "GET", path, retries=0, backend=self.kind)
        if resp.status_code >= 400:
            raise UpstreamUnavailable(f"{self.kind} not ready (HTTP {resp.status_code})")
        return (time.perf_counter() - start) * 1000
