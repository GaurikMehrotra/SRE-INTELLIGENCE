import pytest

from tests.integration.conftest import create_org, register

pytestmark = pytest.mark.integration


async def test_register_login_logout_flow(client_factory) -> None:
    c = await client_factory()
    me = await register(c)
    email = me["user"]["email"]
    assert (await c.get("/api/v1/auth/me")).status_code == 200
    assert (await c.post("/api/v1/auth/logout")).status_code == 200
    assert (await c.get("/api/v1/auth/me")).status_code == 401
    bad = await c.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-123"})
    assert bad.status_code == 401
    ok = await c.post("/api/v1/auth/login", json={"email": email, "password": "a-very-strong-passphrase"})
    assert ok.status_code == 200


async def test_csrf_required_for_cookie_mutations(client_factory) -> None:
    c = await client_factory()
    await register(c)
    r = await c.http.post("/api/v1/orgs", json={"name": "No CSRF"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf_failed"


async def test_refresh_token_rotation_and_reuse_detection(client_factory) -> None:
    c = await client_factory()
    await register(c)
    old_refresh = c.http.cookies.get("sentinel_refresh", path="/api/v1/auth")
    assert (await c.post("/api/v1/auth/refresh")).status_code == 200
    # Replaying the rotated token revokes the session.
    c2 = await client_factory()
    c2.http.cookies.set("sentinel_refresh", old_refresh, path="/api/v1/auth")
    assert (await c2.http.post("/api/v1/auth/refresh")).status_code == 401
    assert (await c.post("/api/v1/auth/refresh")).status_code == 401


async def test_org_creation_installs_defaults(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    assert org["role"] == "owner"
    pol = await c.get(f"/api/v1/orgs/{org['id']}/policies")
    assert pol.status_code == 200 and pol.json()["incident_policy"]["grouping_window_minutes"] == 15


async def test_tenant_isolation_between_orgs(client_factory) -> None:
    alice, bob = await client_factory(), await client_factory()
    await register(alice, "Alice")
    await register(bob, "Bob")
    org_a = await create_org(alice, "A")
    org_b = await create_org(bob, "B")
    assert (await bob.get(f"/api/v1/orgs/{org_a['id']}")).status_code == 404
    assert (await bob.get(f"/api/v1/orgs/{org_a['id']}/members")).status_code == 404
    team = await alice.post(f"/api/v1/orgs/{org_a['id']}/teams", json={"name": "Payments"})
    team_id = team.json()[0]["id"]
    # Bob cannot touch Alice's team through his own org path either.
    r = await bob.patch(f"/api/v1/orgs/{org_b['id']}/teams/{team_id}", json={"name": "pwned"})
    assert r.status_code == 404


async def test_invitation_and_role_enforcement(client_factory) -> None:
    owner, invitee = await client_factory(), await client_factory()
    await register(owner)
    org = await create_org(owner)
    me = await register(invitee)
    inv = await owner.post(
        f"/api/v1/orgs/{org['id']}/invitations", json={"email": me["user"]["email"], "role": "observer"}
    )
    assert inv.status_code == 201
    token = inv.json()["accept_url"].split("token=")[1]
    accepted = await invitee.post("/api/v1/auth/invitations/accept", json={"token": token})
    assert accepted.status_code == 200 and accepted.json()["role"] == "observer"
    # Observers cannot manage members or create teams.
    assert (await invitee.post(f"/api/v1/orgs/{org['id']}/teams", json={"name": "Nope"})).status_code == 403
    assert (await invitee.get(f"/api/v1/orgs/{org['id']}/members")).status_code == 200


async def test_last_owner_cannot_be_demoted(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    members = (await c.get(f"/api/v1/orgs/{org['id']}/members")).json()
    r = await c.patch(f"/api/v1/orgs/{org['id']}/members/{members[0]['id']}", json={"role": "admin"})
    assert r.status_code == 409


async def test_rls_blocks_cross_tenant_rows_without_context() -> None:
    """Defence in depth: a session bound to org A cannot see org B rows even without WHERE org_id."""
    import uuid

    from sqlalchemy import select

    from app.core.db import session_scope
    from app.modules.orgs.models import Organization, Team

    ids = []
    async with session_scope(bypass_rls=True) as s:
        for _ in range(2):
            slug = f"rls-{uuid.uuid4().hex[:8]}"
            org = Organization(name=slug, slug=slug, telemetry_tenant=slug, settings={})
            s.add(org)
            await s.flush()
            s.add(Team(org_id=org.id, name="t", slug="t"))
            ids.append(org.id)
    async with session_scope(org_id=ids[0]) as s:
        visible = (await s.execute(select(Team))).scalars().all()
        assert visible and all(t.org_id == ids[0] for t in visible)
    # Writing a row for another tenant is rejected by the WITH CHECK clause.
    with pytest.raises(Exception, match="row-level security"):
        async with session_scope(org_id=ids[0]) as s:
            s.add(Team(org_id=ids[1], name="x", slug="x"))
            await s.flush()
    async with session_scope() as s:
        assert (await s.execute(select(Team))).scalars().all() == []
