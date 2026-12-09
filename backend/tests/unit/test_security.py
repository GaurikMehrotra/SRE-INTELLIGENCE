import uuid

from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_password,
    parse_api_key,
    password_problems,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    h = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    assert not verify_password("x", "not-a-hash")


def test_password_policy() -> None:
    assert password_problems("short")
    assert password_problems("password1234")
    assert password_problems("alice-is-great-2026", "alice@example.com")
    assert not password_problems("a-very-strong-passphrase", "bob@example.com")


def test_access_token_roundtrip_and_tamper() -> None:
    uid, sid = uuid.uuid4(), uuid.uuid4()
    token, _ = create_access_token(uid, sid)
    payload = decode_access_token(token)
    assert payload and payload["sub"] == str(uid) and payload["sid"] == str(sid)
    assert decode_access_token(token[:-2] + "xx") is None


def test_api_key_format() -> None:
    full, prefix, digest = generate_api_key()
    assert full.startswith(f"snl_{prefix}_")
    assert parse_api_key(full) == prefix
    assert parse_api_key("snl_bad") is None
    assert len(digest) == 64
