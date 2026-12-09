"""Outbound HTTP helpers: timeouts, bounded retries with jitter, optional host allow-list (SSRF guard)."""

from __future__ import annotations

import asyncio
import ipaddress
import random
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.core.errors import UpstreamUnavailable, ValidationFailed

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def validate_outbound_url(url: str, *, allow_private: bool = True) -> str:
    """Validate an outbound URL (scheme, host, allow-list). Private ranges are allowed by default because
    telemetry backends usually live on private networks; link-local/metadata addresses are always blocked."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationFailed("URL must be an absolute http(s) URL", details={"url": url})
    host = parsed.hostname
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or str(ip) == "169.254.169.254":
            raise ValidationFailed("URL host is not allowed", details={"url": url})
        if not allow_private and (ip.is_private or ip.is_loopback):
            raise ValidationFailed("Private addresses are not allowed", details={"url": url})
    except ValueError:
        if host in {"metadata.google.internal", "metadata"}:
            raise ValidationFailed("URL host is not allowed", details={"url": url}) from None
    allowed = get_settings().outbound_allowed_hosts
    if allowed and host not in allowed:
        raise ValidationFailed(
            f"Host '{host}' is not in SENTINEL_OUTBOUND_ALLOWED_HOSTS", details={"url": url}
        )
    return url


async def request_with_retries(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    retries: int | None = None,
    backend: str = "upstream",
    **kwargs: Any,
) -> httpx.Response:
    attempts = (get_settings().telemetry_retries if retries is None else retries) + 1
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            resp = await client.request(method, url, **kwargs)
            if resp.status_code in RETRYABLE_STATUS and attempt < attempts - 1:
                await asyncio.sleep(min(4.0, 0.25 * 2**attempt) + random.uniform(0, 0.2))
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < attempts - 1:
                await asyncio.sleep(min(4.0, 0.25 * 2**attempt) + random.uniform(0, 0.2))
    raise UpstreamUnavailable(
        f"{backend} is unavailable: {type(last_exc).__name__ if last_exc else 'error'}",
        details={"backend": backend},
    )
