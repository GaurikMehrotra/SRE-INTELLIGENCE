import uuid

import pytest

from app.core.db import session_scope
from app.core.security import hash_token
from app.modules.admin.models import Integration
from tests.integration.conftest import create_org, register

pytestmark = pytest.mark.integration


async def _svc(c, org_id: str, name: str, tier: int = 3) -> dict:
    r = await c.post(f"/api/v1/orgs/{org_id}/services", json={"name": name, "tier": tier})
    assert r.status_code == 201, r.text
    return r.json()


async def test_registry_topology_and_blast_radius(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    oid = org["id"]
    gw = await _svc(c, oid, "gateway", 1)
    orders = await _svc(c, oid, "orders", 2)
    db = await _svc(c, oid, "db", 1)
    for src, dst in ((gw, orders), (orders, db)):
        r = await c.post(
            f"/api/v1/orgs/{oid}/dependencies",
            json={"source_service_id": src["id"], "target_service_id": dst["id"]},
        )
        assert r.status_code == 201, r.text
    topo = (await c.get(f"/api/v1/orgs/{oid}/topology")).json()
    assert len(topo["nodes"]) == 3 and len(topo["edges"]) == 2
    br = (await c.get(f"/api/v1/orgs/{oid}/services/{db['id']}/blast-radius")).json()
    assert [s["name"] for s in br["upstream_impact"]] == ["orders", "gateway"]
    assert br["impact_score"] > 0

    # duplicate name conflicts; other tenants cannot see the service
    assert (await c.post(f"/api/v1/orgs/{oid}/services", json={"name": "db"})).status_code == 409
    other = await client_factory()
    await register(other)
    assert (await other.get(f"/api/v1/orgs/{oid}/services")).status_code == 404


async def test_deployments_api_and_webhook_are_idempotent(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    oid = org["id"]
    await _svc(c, oid, "checkout")
    body = {"service": "checkout", "version": "1.2.0", "external_id": "build-42"}
    first = await c.post(f"/api/v1/orgs/{oid}/deployments", json=body)
    assert first.status_code == 201, first.text
    again = await c.post(f"/api/v1/orgs/{oid}/deployments", json=body)
    assert again.json()["id"] == first.json()["id"]

    iid = uuid.uuid4()
    async with session_scope(org_id=uuid.UUID(oid)) as db:
        db.add(
            Integration(
                id=iid,
                org_id=uuid.UUID(oid),
                kind="deployment_webhook",
                name="ci",
                config={},
                webhook_token_hash=hash_token("tok-123"),
            )
        )
    anon = await client_factory()
    url = f"/api/v1/webhooks/deployments/{iid}"
    wbody = {"service": "checkout", "version": "1.3.0", "external_id": "build-43"}
    assert (await anon.post(url, json=wbody, headers={"Authorization": "Bearer nope"})).status_code == 401
    ok = await anon.post(url, json=wbody, headers={"Authorization": "Bearer tok-123"})
    assert ok.status_code == 202 and ok.json()["created"] is True
    dup = await anon.post(url, json=wbody, headers={"Authorization": "Bearer tok-123"})
    assert dup.json()["created"] is False
    assert (
        await anon.post(
            f"/api/v1/webhooks/deployments/{uuid.uuid4()}",
            json=wbody,
            headers={"Authorization": "Bearer tok-123"},
        )
    ).status_code == 404
    deps = (await c.get(f"/api/v1/orgs/{oid}/deployments")).json()
    assert {d["version"] for d in deps} == {"1.2.0", "1.3.0"}
    assert any(d["previous_version"] == "1.2.0" for d in deps if d["version"] == "1.3.0")
