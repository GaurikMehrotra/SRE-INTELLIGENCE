"""Organization slugs and telemetry tenants stay unique under concurrent sign-ups."""

from __future__ import annotations

import asyncio
import uuid

from app.core.db import session_scope
from app.core.deps import Principal
from app.modules.auth.models import User
from app.modules.orgs import service as orgs
from tests.integration.conftest import register


async def test_concurrent_creation_with_the_same_name_gets_distinct_slugs(client_factory) -> None:
    name = f"Race {uuid.uuid4().hex[:6]}"
    clients = [await client_factory() for _ in range(6)]
    for c in clients:
        await register(c)

    responses = await asyncio.gather(*(c.post("/api/v1/orgs", json={"name": name}) for c in clients))

    assert [r.status_code for r in responses] == [201] * 6, [r.text for r in responses]
    slugs = {r.json()["slug"] for r in responses}
    tenants = {r.json()["telemetry_tenant"] for r in responses}
    assert len(slugs) == 6 and len(tenants) == 6


async def test_generated_slug_skips_a_tenant_owned_by_another_org(client_factory) -> None:
    c = await client_factory()
    await register(c)
    base = f"zeta-{uuid.uuid4().hex[:6]}"
    async with session_scope(bypass_rls=True) as db:
        user = User(email=f"{base}@example.com", password_hash="x", full_name="Owner")
        db.add(user)
        await db.flush()
        # Another org already uses the tenant that the next generated slug would derive.
        await orgs.create_org(
            db, Principal(kind="user", user=user), "Other", f"{base}-x", telemetry_tenant=base
        )

    r = await c.post("/api/v1/orgs", json={"name": base})
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == f"{base}-2"
    assert r.json()["telemetry_tenant"] == f"{base}-2"


async def test_explicit_slug_conflicts_are_still_reported(client_factory) -> None:
    c = await client_factory()
    await register(c)
    slug = f"fixed-{uuid.uuid4().hex[:6]}"
    assert (await c.post("/api/v1/orgs", json={"name": "One", "slug": slug})).status_code == 201
    r = await c.post("/api/v1/orgs", json={"name": "Two", "slug": slug})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "slug_taken"
