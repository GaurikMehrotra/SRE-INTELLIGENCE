import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_list_settings_accept_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Docker Compose and .env files pass plain text, not JSON.
    monkeypatch.setenv("SENTINEL_CORS_ORIGINS", "http://localhost:3000, https://app.example.com")
    monkeypatch.setenv("SENTINEL_OUTBOUND_ALLOWED_HOSTS", "hooks.slack.com")
    s = Settings(_env_file=None)
    assert s.cors_origins == ["http://localhost:3000", "https://app.example.com"]
    assert s.outbound_allowed_hosts == ["hooks.slack.com"]


def test_empty_list_setting_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTINEL_OUTBOUND_ALLOWED_HOSTS", "")
    assert Settings(_env_file=None).outbound_allowed_hosts == []


def test_production_requires_real_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTINEL_ENV", "production")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
