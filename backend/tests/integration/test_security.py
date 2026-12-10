"""Security regression tests: SSRF on integrations, audit-log integrity, lockout, injection payloads, webhooks."""

import uuid

import pytest
from sqlalchemy import text

from tests.integration.conftest import create_org, register

pytestmark = pytest.mark.integration

PAYLOAD = "'; DROP TABLE incidents; -- <script>alert(1)</script> {{7*7}} ${jndi:ldap://x}"


async def test_integrations_refuse_metadata_and_link_local_urls(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}/integrations"
    for kind, url in (
        ("prometheus", "http://169.254.169.254/latest/meta-data"),
        ("loki", "http://[::ffff:169.254.169.254]:3100"),
        ("tempo", "http://metadata.google.internal"),
        ("grafana", "http://169.254.169.254"),
        ("sandbox_controller", "http://[fd00:ec2::254]"),
    ):
        r = await c.post(base, json={"kind": kind, "name": f"x-{kind}", "config": {"base_url": url}})
        assert r.status_code == 422, (kind, r.text)
    llm = await c.post(
        base,
        json={
            "kind": "llm",
            "name": "llm",
            "config": {
                "provider": "openai_compatible",
                "model": "m",
                "base_url": "http://169.254.169.254/v1",
            },
        },
    )
    assert llm.status_code == 422
    ok = await c.post(
        base, json={"kind": "prometheus", "name": "prom", "config": {"base_url": "http://prometheus:9090"}}
    )
    assert ok.status_code == 201, ok.text


async def test_audit_log_is_append_only() -> None:
    from datetime import UTC, datetime

    from app.core.db import session_scope
    from app.modules.audit.models import AuditEvent
    from app.modules.orgs.models import Organization

    slug = f"audit-{uuid.uuid4().hex[:8]}"
    async with session_scope(bypass_rls=True) as s:
        org = Organization(name=slug, slug=slug, telemetry_tenant=slug, settings={})
        s.add(org)
        await s.flush()
        ev = AuditEvent(
            org_id=org.id,
            actor_type="system",
            action="test.event",
            summary="original",
            created_at=datetime.now(UTC),
        )
        s.add(ev)
        await s.flush()
        org_id, ev_id = org.id, ev.id
    for scope in ({"org_id": org_id}, {"bypass_rls": True}):
        with pytest.raises(Exception, match="permission denied|append-only"):
            async with session_scope(**scope) as s:
                await s.execute(
                    text("UPDATE audit_events SET summary = 'tampered' WHERE id = :i"), {"i": ev_id}
                )
    async with session_scope(org_id=org_id) as s:
        summary = (
            await s.execute(text("SELECT summary FROM audit_events WHERE id = :i"), {"i": ev_id})
        ).scalar_one()
    assert summary == "original"


async def test_account_locks_after_repeated_failures(client_factory) -> None:
    from app.core.redis import get_redis

    c = await client_factory()
    me = await register(c)
    email = me["user"]["email"]
    anon = await client_factory()
    for _ in range(10):
        r = await anon.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-123"})
        assert r.status_code == 401
    await get_redis().flushdb()  # take per-IP/per-email rate limits out of the picture
    r = await anon.post("/api/v1/auth/login", json={"email": email, "password": "a-very-strong-passphrase"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_locked"


async def test_login_is_rate_limited_per_email(client_factory) -> None:
    anon = await client_factory()
    email = f"nobody-{uuid.uuid4().hex[:8]}@example.com"
    codes = [
        (await anon.post("/api/v1/auth/login", json={"email": email, "password": "x" * 12})).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [401] * 10 and 429 in codes[10:]


async def test_injection_payloads_are_stored_inert(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    r = await c.post(f"/api/v1/orgs/{oid}/incidents", json={"title": PAYLOAD[:190], "severity": "SEV-3"})
    assert r.status_code == 201, r.text
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["title"] == PAYLOAD[:190]
    for path in ("incidents", "alerts", "services", "runbooks", "audit-events"):
        q = await c.get(f"/api/v1/orgs/{oid}/{path}", params={"q": PAYLOAD[:90]})
        assert q.status_code == 200, (path, q.text)
    # The table still exists and only this org's incident is visible.
    listed = (await c.get(f"/api/v1/orgs/{oid}/incidents")).json()
    assert listed["total"] == 1


async def test_webhooks_require_the_matching_integration_token(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}/integrations"
    ra = await c.post(base, json={"kind": "deployment_webhook", "name": "Deploys A"})
    assert ra.status_code == 201, ra.text
    a = ra.json()
    b = (await c.post(base, json={"kind": "alert_webhook", "name": "Alerts B"})).json()
    anon = await client_factory()
    body = {"service": "svc", "version": "1.0.0"}
    url = f"/api/v1/webhooks/deployments/{a['id']}"
    assert (await anon.post(url, json=body)).status_code == 401
    assert (await anon.post(url, json=body, headers={"Authorization": "Bearer wrong"})).status_code == 401
    # B's valid token must not authenticate A's endpoint.
    cross = await anon.post(url, json=body, headers={"Authorization": f"Bearer {b['webhook_token']}"})
    assert cross.status_code == 401
    good = await anon.post(url, json=body, headers={"X-Sentinel-Token": a["webhook_token"]})
    assert good.status_code != 401


async def test_foreign_ids_and_orgs_are_not_found(client_factory) -> None:
    a = await client_factory()
    await register(a)
    oa = (await create_org(a))["id"]
    inc = (
        await a.post(f"/api/v1/orgs/{oa}/incidents", json={"title": "A's incident", "severity": "SEV-3"})
    ).json()
    b = await client_factory()
    await register(b)
    ob = (await create_org(b))["id"]
    assert (await b.get(f"/api/v1/orgs/{oa}/incidents/{inc['id']}")).status_code == 404
    assert (await b.get(f"/api/v1/orgs/{ob}/incidents/{inc['id']}")).status_code == 404
    assert (await b.get(f"/api/v1/orgs/{oa}/members")).status_code == 404
    assert (
        await b.post(f"/api/v1/orgs/{oa}/invitations", json={"email": "x@example.com", "role": "viewer"})
    ).status_code == 404
    assert (await b.get(f"/api/v1/orgs/{oa}/audit")).status_code == 404
