"""Symmetric encryption for stored credentials (Fernet, with key rotation support)."""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings


@lru_cache
def _fernet() -> MultiFernet:
    s = get_settings()
    raw = [k.strip() for k in s.encryption_keys.get_secret_value().split(",") if k.strip()]
    if not raw:
        if s.is_production:
            raise RuntimeError("SENTINEL_ENCRYPTION_KEYS is required")
        # Development fallback: deterministic key derived from the JWT secret (documented, never in prod).
        derived = base64.urlsafe_b64encode(hashlib.sha256(s.jwt_secret.get_secret_value().encode()).digest())
        raw = [derived.decode()]
    return MultiFernet([Fernet(k.encode()) for k in raw])


def encrypt_secret(value: str) -> bytes:
    return _fernet().encrypt(value.encode())


def decrypt_secret(token: bytes | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken as exc:  # key rotated away or corrupted
        raise RuntimeError("Unable to decrypt stored secret; check SENTINEL_ENCRYPTION_KEYS") from exc


def rotate_secret(token: bytes) -> bytes:
    return _fernet().rotate(bytes(token))
