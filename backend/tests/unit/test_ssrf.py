import socket

import pytest

from app.core.errors import ValidationFailed
from app.core.http import ensure_safe_target, validate_outbound_url


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://[fd00:ec2::254]/",
        "http://[::ffff:169.254.169.254]/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://0.0.0.0:9090",
        "http://224.0.0.1/",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_",
        "not-a-url",
    ],
)
def test_blocked_targets(url: str) -> None:
    with pytest.raises(ValidationFailed):
        validate_outbound_url(url)


@pytest.mark.parametrize(
    "url",
    ["http://prometheus:9090", "http://10.0.0.5:3100", "http://localhost:3200", "https://api.anthropic.com"],
)
def test_allowed_targets(url: str) -> None:
    assert validate_outbound_url(url) == url


def test_private_ranges_can_be_refused() -> None:
    with pytest.raises(ValidationFailed):
        validate_outbound_url("http://10.0.0.5", allow_private=False)


def test_allow_list(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import http

    monkeypatch.setattr(http.get_settings(), "outbound_allowed_hosts", ["prometheus"])
    assert validate_outbound_url("http://prometheus:9090")
    with pytest.raises(ValidationFailed, match="not in SENTINEL_OUTBOUND_ALLOWED_HOSTS"):
        validate_outbound_url("http://evil.example.com")


async def test_hostname_resolving_to_metadata_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def fake_getaddrinfo(host, port, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ValidationFailed, match="not allowed"):
        await ensure_safe_target("http://innocent.example.com")


async def test_loopback_hostname_is_allowed() -> None:
    await ensure_safe_target("http://localhost:9090")
