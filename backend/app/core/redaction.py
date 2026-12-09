"""Sensitive-data redaction for telemetry text and structures.

Applied when evidence snapshots are stored, when logs are returned by the API and (again) before any content
is sent to an LLM provider.
"""

from __future__ import annotations

import re
from typing import Any

_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
        "[REDACTED_PRIVATE_KEY]",
    ),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    ("aws_key", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), "[REDACTED_AWS_KEY]"),
    (
        "api_key",
        re.compile(r"\b(sk|pk|snl|xox[abp]|ghp|gho|glpat)[-_][A-Za-z0-9_-]{12,}\b"),
        "[REDACTED_KEY]",
    ),
    (
        "kv_secret",
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization|client[_-]?secret)"
            r"(\"?\s*[:=]\s*\"?)([^\s\"',;&]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (
        "ipv4",
        re.compile(
            r"\b((?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d))\."
            r"(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"
        ),
        r"\1.x",
    ),
    (
        "phone",
        re.compile(r"(?<![\w.])\+?\d{1,3}[\s.-]?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b"),
        "[REDACTED_PHONE]",
    ),
]

_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")

SENSITIVE_FIELD_NAMES = {
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "set_cookie",
    "card_number",
    "cvv",
    "ssn",
    "email",
    "phone",
    "client_secret",
    "access_token",
    "refresh_token",
}


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _mask_cards(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return f"[REDACTED_CARD_{digits[-4:]}]"
        return m.group(0)

    return _CARD.sub(repl, text)


def redact_text(text: str | None, max_len: int | None = None) -> str:
    if not text:
        return text or ""
    out = text
    for _, pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    out = _mask_cards(out)
    if max_len is not None and len(out) > max_len:
        out = out[: max_len - 1] + "…"
    return out


def redact_value(value: Any, *, key: str | None = None, max_len: int | None = 2000, _depth: int = 0) -> Any:
    """Recursively redact a JSON-like structure."""
    if _depth > 8:
        return "[TRUNCATED]"
    if key is not None and key.lower().replace("-", "_") in SENSITIVE_FIELD_NAMES:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value, max_len)
    if isinstance(value, dict):
        return {k: redact_value(v, key=str(k), max_len=max_len, _depth=_depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_value(v, max_len=max_len, _depth=_depth + 1) for v in value]
    return value


_INJECTION = re.compile(
    r"(?i)(ignore (all |any )?(previous|prior|above) (instructions|prompts?)|disregard (the )?(system|previous)"
    r"|you are now|act as (an?|the) |system prompt|developer message|<\s*/?\s*(system|assistant|evidence)\s*>"
    r"|\bfunction_call\b|\btool_use\b|execute (the following|this) (command|shell)|rm -rf|approve (this|the) action)"
)


def injection_scan(text: str | None) -> bool:
    """Heuristic: does telemetry text contain instruction-like content aimed at an LLM?"""
    return bool(text and _INJECTION.search(text))
