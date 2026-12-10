import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.db import session_scope
from app.modules.alerts import engine
from app.modules.alerts.models import Alert, AlertRule
from app.modules.orgs.models import Organization
from tests.integration.conftest import create_org, register

pytestmark = pytest.mark.integration


async def test_rule_fires_creates_incident_and_resolves_with_hysteresis(client_factory, monkeypatch) -> None:
    c = await client_factory()
    await register(c)
    oid = uuid.UUID((await create_org(c))["id"])
    await c.post(f"/api/v1/orgs/{oid}/services", json={"name": "orders", "tier": 1})
    current: dict[str, float | None] = {"orders": 0.5}

    async def fake_values(tel, signal, window, names):
        return ({"orders": current["orders"]} if signal == "error_rate" else {}), {}

    monkeypatch.setattr(engine, "_values", fake_values)
    clock = [datetime.now(UTC)]

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    monkeypatch.setattr(engine, "datetime", FakeDT)
    monkeypatch.setattr(engine, "get_redis", lambda: (_ for _ in ()).throw(RuntimeError("no redis")))

    async def tick(minutes: float) -> engine.EvalSummary:
        clock[0] += timedelta(minutes=minutes)
        async with session_scope(org_id=oid) as db:
            org = await db.get(Organization, oid)
            # keep only the error-rate default rule so other signals (no data) do not interfere
            for r in (await db.execute(AlertRule.__table__.select().where(AlertRule.org_id == oid))).all():
                if r.signal != "error_rate":
                    rule = await db.get(AlertRule, r.id)
                    rule.enabled = False
            return await engine.evaluate_org(db, org)

    assert (await tick(0)).fired == 0  # pending
    fired = await tick(1.5)
    assert fired.fired == 1 and len(fired.incidents) == 1
    assert (await tick(0.5)).fired == 0  # still firing → dedup
    current["orders"] = 0.0
    assert (await tick(0.5)).resolved == 0  # first clear evaluation: hysteresis keeps it open
    assert (await tick(0.5)).resolved == 1

    async with session_scope(org_id=oid) as db:
        alerts = (await db.execute(Alert.__table__.select().where(Alert.org_id == oid))).all()
    assert len(alerts) == 1 and alerts[0].status == "resolved" and alerts[0].occurrence_count >= 2
    assert alerts[0].severity == "SEV-1"  # SEV-2 rule + tier-1 user-facing + 10x magnitude, capped
    incs = (await c.get(f"/api/v1/orgs/{oid}/incidents")).json()
    assert incs["total"] == 1 and incs["items"][0]["source"] == "alert"


async def test_cascade_groups_into_one_incident_regardless_of_evaluation_order(
    client_factory, monkeypatch
) -> None:
    """gateway → orders → payments → partner fail together. Services are created (and so evaluated) in
    the order seen live: payments, then gateway, which is not adjacent to it, then orders, which links
    the two. Before alerts were ingested by dependency depth this split the cascade into two incidents."""
    c = await client_factory()
    await register(c)
    oid = uuid.UUID((await create_org(c))["id"])
    base = f"/api/v1/orgs/{oid}"
    ids = {}
    for name in ("payments", "gateway", "orders", "partner"):
        r = await c.post(f"{base}/services", json={"name": name, "tier": 1})
        ids[name] = r.json()["id"]
    for src, dst in (("gateway", "orders"), ("orders", "payments"), ("payments", "partner")):
        r = await c.post(
            f"{base}/dependencies", json={"source_service_id": ids[src], "target_service_id": ids[dst]}
        )
        assert r.status_code == 201, r.text

    failing = {"gateway": 0.4, "orders": 1.0, "payments": 1.0}  # partner itself exports no request metrics

    async def fake_values(tel, signal, window, names):
        return (failing if signal == "error_rate" else {}), {}

    monkeypatch.setattr(engine, "_values", fake_values)
    clock = [datetime.now(UTC)]

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    monkeypatch.setattr(engine, "datetime", FakeDT)
    monkeypatch.setattr(engine, "get_redis", lambda: (_ for _ in ()).throw(RuntimeError("no redis")))

    async def tick(minutes: float) -> engine.EvalSummary:
        clock[0] += timedelta(minutes=minutes)
        async with session_scope(org_id=oid) as db:
            org = await db.get(Organization, oid)
            for r in (await db.execute(AlertRule.__table__.select().where(AlertRule.org_id == oid))).all():
                if r.signal != "error_rate":
                    (await db.get(AlertRule, r.id)).enabled = False
            return await engine.evaluate_org(db, org)

    await tick(0)
    fired = await tick(1.5)
    assert fired.fired == 3
    incs = (await c.get(f"{base}/incidents")).json()
    assert incs["total"] == 1, [i["title"] for i in incs["items"]]
    assert "payments" in incs["items"][0]["title"]  # opened by the deepest failing service
