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


_METADATA_HOSTS = {"metadata", "metadata.google.internal", "metadata.azure.com", "instance-data"}
_METADATA_IPS = {"169.254.169.254", "fd00:ec2::254", "100.100.100.200"}


def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> str | None:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        str(ip) in _METADATA_IPS
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or (ip.is_reserved and not ip.is_loopback)
    ):
        return "URL host is not allowed"
    if not allow_private and (ip.is_private or ip.is_loopback):
        return "Private addresses are not allowed"
    return None


def validate_outbound_url(url: str, *, allow_private: bool = True) -> str:
    """Validate an outbound URL (scheme, host, allow-list). Private ranges are allowed by default because
    telemetry backends usually live on private networks; link-local/metadata addresses are always blocked.
    This checks the literal host only; call :func:`ensure_safe_target` before connecting to also check DNS."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationFailed("URL must be an absolute http(s) URL", details={"url": url})
    host = parsed.hostname.lower().rstrip(".")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if host in _METADATA_HOSTS:
            raise ValidationFailed("URL host is not allowed", details={"url": url}) from None
    else:
        reason = _blocked_ip(ip, allow_private)
        if reason:
            raise ValidationFailed(reason, details={"url": url})
    allowed = get_settings().outbound_allowed_hosts
    if allowed and host not in allowed:
        raise ValidationFailed(
            f"Host '{host}' is not in SENTINEL_OUTBOUND_ALLOWED_HOSTS", details={"url": url}
        )
    return url


async def ensure_safe_target(url: str, *, allow_private: bool = True) -> None:
    """validate_outbound_url plus a DNS check: every address the host resolves to must be allowed, so a
    name pointing at a metadata or link-local address is refused. Unresolvable hosts are left to fail on
    connect. (A DNS answer that changes between this check and the connection is not covered.)"""
    validate_outbound_url(url, allow_private=allow_private)
    host = urlparse(url).hostname or ""
    try:
        ipaddress.ip_address(host)
        return  # literal address: already checked
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return
    for info in infos:
        addr = str(info[4][0]).split("%")[0]
        reason = _blocked_ip(ipaddress.ip_address(addr), allow_private)
        if reason:
            raise ValidationFailed(reason, details={"url": url, "resolved": addr})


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
