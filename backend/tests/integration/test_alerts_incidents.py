import uuid

import pytest

from app.core.db import session_scope
from app.core.security import hash_token
from app.modules.admin.models import Integration
from tests.integration.conftest import create_org, register

pytestmark = pytest.mark.integration


async def _setup(client_factory):
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    oid = org["id"]
    ids = {}
    for name, tier in (("gateway", 1), ("orders", 2)):
        r = await c.post(f"/api/v1/orgs/{oid}/services", json={"name": name, "tier": tier})
        ids[name] = r.json()["id"]
    await c.post(
        f"/api/v1/orgs/{oid}/dependencies",
        json={"source_service_id": ids["gateway"], "target_service_id": ids["orders"]},
    )
    iid = uuid.uuid4()
    async with session_scope(org_id=uuid.UUID(oid)) as db:
        db.add(
            Integration(
                id=iid,
                org_id=uuid.UUID(oid),
                kind="alertmanager_webhook",
                name="am",
                config={},
                webhook_token_hash=hash_token("am-token"),
            )
        )
    return c, org, ids, f"/api/v1/webhooks/alertmanager/{iid}"


def am(
    status: str,
    service: str,
    name: str = "HighErrorRate",
    severity: str = "critical",
    tenant: str | None = None,
):
    labels = {"alertname": name, "service": service, "severity": severity}
    if tenant:
        labels["sentinel_tenant"] = tenant
    return {
        "version": "4",
        "alerts": [
            {
                "status": status,
                "labels": labels,
                "annotations": {"summary": f"{service} errors"},
                "startsAt": "2026-01-01T00:00:00Z",
            }
        ],
    }


async def test_alertmanager_dedup_grouping_and_incident_lifecycle(client_factory) -> None:
    c, org, ids, url = await _setup(client_factory)
    oid = org["id"]
    hook = await client_factory()
    h = {"Authorization": "Bearer am-token"}

    first = (await hook.post(url, json=am("firing", "orders"), headers=h)).json()
    assert first["created"] == 1 and len(first["incidents"]) == 1
    assert (await hook.post(url, json=am("firing", "orders"), headers=h)).json()["deduplicated"] == 1
    other_tenant = (
        await hook.post(url, json=am("firing", "orders", tenant="someone-else"), headers=h)
    ).json()
    assert other_tenant["ignored"] == 1 and other_tenant["created"] == 0
    neighbour = (await hook.post(url, json=am("firing", "gateway", severity="warning"), headers=h)).json()
    assert (
        neighbour["created"] == 1 and neighbour["incidents"] == first["incidents"]
    )  # grouped, not a new one

    incs = (await c.get(f"/api/v1/orgs/{oid}/incidents")).json()
    assert incs["total"] == 1
    inc = incs["items"][0]
    assert inc["alert_count"] == 2 and inc["severity"] == "SEV-1" and inc["status"] == "triggered"
    assert {s["name"] for s in inc["services"]} == {"orders", "gateway"}
    alerts = (await c.get(f"/api/v1/orgs/{oid}/alerts", params={"incident_id": inc["id"]})).json()
    orders_alert = next(a for a in alerts["items"] if a["service_name"] == "orders")
    assert orders_alert["occurrence_count"] == 2 and orders_alert["severity_reasons"]

    base = f"/api/v1/orgs/{oid}/incidents/{inc['id']}"
    assert (await c.post(f"{base}/status", json={"status": "closed"})).status_code == 409
    r = await c.post(f"{base}/status", json={"status": "investigating"})
    assert r.status_code == 200 and r.json()["acknowledged_at"] and r.json()["owner_id"]
    assert (await c.post(f"{base}/status", json={"status": "resolved"})).status_code == 422
    r = await c.post(
        f"{base}/status", json={"status": "resolved", "resolution_summary": "Rolled back orders v2"}
    )
    assert r.status_code == 200 and r.json()["metrics"]["time_to_resolve_seconds"] is not None
    blocked = await c.post(f"{base}/status", json={"status": "closed"})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "postmortem_required"
    note = await c.post(f"{base}/notes", json={"body": "Error spike started after deploy", "kind": "finding"})
    assert note.status_code == 201
    kinds = [e["kind"] for e in (await c.get(f"{base}/timeline")).json()]
    assert {"created", "alert_linked", "status_changed", "finding_added"} <= set(kinds)

    resolved = (await hook.post(url, json=am("resolved", "orders"), headers=h)).json()
    assert resolved["resolved"] == 1


async def test_correlation_records_gaps_when_backends_are_down(client_factory) -> None:
    c, org, ids, url = await _setup(client_factory)
    oid = org["id"]
    r = await c.post(
        f"/api/v1/orgs/{oid}/incidents",
        json={"title": "Checkout failing", "severity": "SEV-2", "service_ids": [ids["orders"]]},
    )
    assert r.status_code == 201, r.text
    inc_id = r.json()["id"]
    run = (await c.get(f"/api/v1/orgs/{oid}/incidents/{inc_id}/correlation")).json()
    assert run["status"] == "queued"

    from app.workers.tasks_incidents import _run_correlation

    assert await _run_correlation(uuid.UUID(oid), uuid.UUID(run["id"])) == "succeeded"
    done = (await c.get(f"/api/v1/orgs/{oid}/incidents/{inc_id}/correlation")).json()
    assert done["status"] == "succeeded"
    assert any(g["kind"] == "backend_unavailable" for g in done["gaps"])
    assert done["sufficiency"]["sufficient"] is False
    assert done["services_considered"][:1] == ["orders"]
    assert (await c.post(f"/api/v1/orgs/{oid}/incidents/{inc_id}/correlate")).status_code == 202


async def test_manual_alert_and_rule_crud_permissions(client_factory) -> None:
    c, org, ids, _ = await _setup(client_factory)
    oid = org["id"]
    rules = (await c.get(f"/api/v1/orgs/{oid}/alert-rules")).json()
    assert len(rules) >= 9 and all('sentinel_tenant="' in r["promql"] for r in rules)
    bad = await c.post(
        f"/api/v1/orgs/{oid}/alert-rules", json={"name": "x rule", "signal": "error_rate", "threshold": 5}
    )
    assert bad.status_code == 422
    ok = await c.post(
        f"/api/v1/orgs/{oid}/alert-rules",
        json={
            "name": "Orders errors",
            "signal": "error_rate",
            "threshold": 0.1,
            "service_id": ids["orders"],
            "severity": "SEV-2",
        },
    )
    assert ok.status_code == 201 and 'service=~"orders"' in ok.json()["promql"]
    sim = await c.post(
        f"/api/v1/orgs/{oid}/alerts",
        json={"title": "Drill", "simulated": True, "severity": "SEV-4", "service_id": ids["orders"]},
    )
    assert sim.status_code == 201 and sim.json()["title"].startswith("[SIMULATED]")
    assert sim.json()["incident_id"] is None  # SEV-4 is below the auto-create threshold
    a_id = sim.json()["id"]
    assert (await c.post(f"/api/v1/orgs/{oid}/alerts/{a_id}/acknowledge")).json()["status"] == "acknowledged"
    assert (await c.post(f"/api/v1/orgs/{oid}/alerts/{a_id}/resolve", json={})).json()["status"] == "resolved"
    assert (await c.delete(f"/api/v1/orgs/{oid}/alert-rules/{ok.json()['id']}")).status_code == 204
