"""Evaluation runs and SaaS administration: API keys, integrations, audit, quotas, retention, flags,
usage, exports, retention purge and organisation purge."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.db import session_scope
from app.modules.admin import maintenance
from app.modules.audit.models import AuditEvent
from app.modules.evaluation import service as evaluation
from app.modules.incidents.models import Incident
from app.modules.orgs.models import Membership, Organization
from tests.integration.conftest import create_org, register


async def _member(client_factory, oid: str, role: str):
    c2 = await client_factory()
    user = (await register(c2, f"{role} user"))["user"]
    async with session_scope(bypass_rls=True) as db:
        db.add(Membership(org_id=uuid.UUID(oid), user_id=uuid.UUID(user["id"]), role=role))
    return c2


async def test_replay_evaluation_run_history_and_compare(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}/evaluation"
    ds = (await c.get(f"{base}/datasets")).json()
    assert ds[0]["version"] == "v1" and len(ds[0]["scenarios"]) >= 15
    assert (await c.post(f"{base}/runs", json={"scenario_ids": ["nope"]})).status_code == 404
    assert (await c.post(f"{base}/runs", json={"include_ai": True})).json()["error"]["code"] == "ai_disabled"
    ids = ["bad-payment-deploy", "benign-deploy", "multiple-failures"]
    runs = []
    for _ in range(2):
        r = await c.post(f"{base}/runs", json={"scenario_ids": ids, "notes": "ci"})
        assert r.status_code == 202 and r.json()["status"] == "queued"
        assert await evaluation.execute(uuid.UUID(oid), uuid.UUID(r.json()["id"])) == "completed"
        runs.append(r.json()["id"])
    detail = (await c.get(f"{base}/runs/{runs[0]}")).json()
    assert detail["status"] == "completed" and [x["scenario_id"] for x in detail["results"]] == ids
    assert all(x["status"] == "passed" for x in detail["results"])
    assert detail["summary"]["pass_rate"] == 1.0 and detail["summary"]["metrics"]["top1_root_cause"] == 1.0
    cmp = (await c.get(f"{base}/runs/compare", params={"base": runs[0], "target": runs[1]})).json()
    top1 = next(m for m in cmp["metrics"] if m["metric"] == "top1_root_cause")
    assert top1["verdict"] == "same" and len(cmp["scenarios"]) == 3
    assert len((await c.get(f"{base}/runs")).json()) == 2
    # observers can read but not run
    obs = await _member(client_factory, oid, "observer")
    assert (await obs.get(f"{base}/runs")).status_code == 200
    assert (await obs.post(f"{base}/runs", json={})).status_code == 403
    # disabling the feature flag blocks new runs
    assert (
        await c.put(f"/api/v1/orgs/{oid}/feature-flags", json={"flags": {"evaluation": False}})
    ).status_code == 200
    assert (await c.post(f"{base}/runs", json={})).json()["error"]["code"] == "feature_disabled"


async def test_api_keys_lifecycle_and_privilege_ceiling(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}/api-keys"
    assert (await c.post(base, json={"name": "ci", "role": "owner"})).status_code == 422
    r = await c.post(base, json={"name": "ci deploys", "role": "engineer", "expires_in_days": 30})
    assert r.status_code == 201 and r.json()["key"].startswith("snl_")
    key = r.json()["key"]
    anon = await client_factory()
    me = await anon.get(f"/api/v1/orgs/{oid}/services", headers={"Authorization": f"Bearer {key}"})
    assert me.status_code == 200
    forbidden = await anon.get(base, headers={"Authorization": f"Bearer {key}"})
    assert forbidden.status_code == 403
    assert all("key" not in k for k in (await c.get(base)).json())
    assert (await c.delete(f"{base}/{r.json()['id']}")).json()["revoked_at"]
    after = await anon.get(f"/api/v1/orgs/{oid}/services", headers={"Authorization": f"Bearer {key}"})
    assert after.status_code == 401
    admin = await _member(client_factory, oid, "admin")
    assert (await admin.post(base, json={"name": "admin automation", "role": "admin"})).status_code == 201
    sre = await _member(client_factory, oid, "sre_engineer")
    assert (await sre.post(base, json={"name": "sre key", "role": "engineer"})).status_code == 403


async def test_integrations_webhook_tokens_and_secrets(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}/integrations"
    bad = await c.post(base, json={"kind": "prometheus", "name": "prom", "config": {"base_url": "not a url"}})
    assert bad.status_code == 422
    llm = await c.post(
        base,
        json={
            "kind": "llm",
            "name": "Claude",
            "config": {"provider": "anthropic", "model": "test-model"},
            "secret": "sk-secret-value",
        },
    )
    assert llm.status_code == 201, llm.text
    assert llm.json()["has_secret"] and "sk-secret" not in llm.text
    dup = await c.post(
        base, json={"kind": "llm", "name": "Other", "config": {"provider": "openai", "model": "m"}}
    )
    assert dup.json()["error"]["code"] == "integration_exists"
    hook = (await c.post(base, json={"kind": "deployment_webhook", "name": "CI"})).json()
    token = hook["webhook_token"]
    assert hook["webhook_url"].endswith(f"/api/v1/webhooks/deployments/{hook['id']}") and token
    anon = await client_factory()
    url = f"/api/v1/webhooks/deployments/{hook['id']}"
    payload = {"service": "nope", "version": "1.0.0"}
    first = await anon.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert first.status_code != 401
    rotated = (await c.post(f"{base}/{hook['id']}/rotate-webhook-token")).json()
    assert rotated["webhook_token"] != token
    stale = await anon.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert stale.status_code == 401
    test = (await c.post(f"{base}/{hook['id']}/test")).json()
    assert test["ok"] is True and test["status"] == "ok"
    eff = {e["kind"]: e for e in (await c.get(f"{base}/effective")).json()}
    assert eff["llm"]["source"] == "integration" and eff["llm"]["detail"] == "anthropic/test-model"
    patched = await c.patch(f"{base}/{llm.json()['id']}", json={"enabled": False})
    assert patched.json()["enabled"] is False
    assert (await c.delete(f"{base}/{hook['id']}")).status_code == 204
    engineer = await _member(client_factory, oid, "engineer")
    assert (await engineer.get(base)).status_code == 403


async def test_audit_quotas_retention_usage_overview(client_factory) -> None:
    c = await client_factory()
    await register(c)
    oid = (await create_org(c))["id"]
    base = f"/api/v1/orgs/{oid}"
    for i in range(3):
        await c.post(f"{base}/teams", json={"name": f"Team {i}"})
    page = (await c.get(f"{base}/audit-events", params={"limit": 2})).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    nxt = (await c.get(f"{base}/audit-events", params={"limit": 2, "cursor": page["next_cursor"]})).json()
    assert {e["id"] for e in nxt["items"]}.isdisjoint({e["id"] for e in page["items"]})
    teams = (await c.get(f"{base}/audit-events", params={"action": "team."})).json()["items"]
    assert teams and all(e["action"].startswith("team.") for e in teams)

    admin = await _member(client_factory, oid, "admin")
    assert (await admin.put(f"{base}/quotas", json={"max_services": 5})).status_code == 403
    q = await c.put(f"{base}/quotas", json={"max_services": 1, "ai_monthly_cost_budget_usd": 3.5})
    assert q.status_code == 200 and q.json()["max_services"] == 1
    assert (await c.post(f"{base}/services", json={"name": "svc-a"})).status_code == 201
    over = await c.post(f"{base}/services", json={"name": "svc-b"})
    assert over.status_code == 429 or over.json()["error"]["code"].startswith("quota")

    assert (await c.put(f"{base}/retention", json={"audit_days": 10})).status_code == 422
    ret = await admin.put(f"{base}/retention", json={"alerts_days": 30})
    assert ret.status_code == 200 and ret.json()["alerts_days"] == 30

    usage = (await c.get(f"{base}/usage")).json()
    assert usage["ai_cost_budget_usd"] == 3.5 and usage["counts"]["services"] == 1
    ov = (await c.get(f"{base}/overview")).json()
    assert ov["services"]["total"] == 1 and ov["ai"]["enabled"] is False
    assert {i["kind"] for i in ov["integrations"]} >= {"prometheus", "llm", "sandbox_controller"}
    flags = {f["key"]: f for f in (await c.get(f"{base}/feature-flags")).json()}
    assert "ai_assistant" in flags
    assert (await c.put(f"{base}/feature-flags", json={"flags": {"bogus": True}})).status_code == 422


async def test_export_retention_purge_and_org_purge(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    oid = org["id"]
    base = f"/api/v1/orgs/{oid}"
    svc = (await c.post(f"{base}/services", json={"name": "orders"})).json()
    inc = (
        await c.post(
            f"{base}/incidents", json={"title": "Old outage", "severity": "SEV-3", "service_ids": [svc["id"]]}
        )
    ).json()
    exp = await c.post(f"{base}/exports")
    assert exp.status_code == 202
    assert (await c.post(f"{base}/exports")).json()["error"]["code"] == "export_in_progress"
    assert await maintenance.build_export(uuid.UUID(oid), uuid.UUID(exp.json()["id"])) == "completed"
    dl = await c.get(f"{base}/exports/{exp.json()['id']}/download")
    assert dl.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(dl.content))
    assert {"manifest.json", "incidents.jsonl", "services.jsonl", "api_keys.jsonl"} <= set(zf.namelist())
    assert b"Old outage" in zf.read("incidents.jsonl")
    assert b"key_hash" not in zf.read("api_keys.jsonl")

    old = datetime.now(UTC) - timedelta(days=800)
    async with session_scope(bypass_rls=True) as db:
        await db.execute(
            update(Incident)
            .where(Incident.id == uuid.UUID(inc["id"]))
            .values(status="closed", resolved_at=old)
        )
    async with session_scope(org_id=uuid.UUID(oid)) as db:
        o = await db.get(Organization, uuid.UUID(oid))
        removed = await maintenance.purge_org(db, o)
    assert removed["incidents"] == 1
    assert (await c.get(f"{base}/incidents/{inc['id']}")).status_code == 404

    assert (await c.post(f"{base}/deletion", json={"confirm_slug": org["slug"]})).status_code == 200
    async with session_scope(bypass_rls=True) as db:
        await db.execute(
            update(Organization).where(Organization.id == uuid.UUID(oid)).values(deletion_requested_at=old)
        )
    assert org["slug"] in await maintenance.purge_deleted_orgs()
    async with session_scope(bypass_rls=True) as db:
        assert await db.get(Organization, uuid.UUID(oid)) is None
        trail = (
            await db.execute(
                select(AuditEvent).where(AuditEvent.action == "org.purged", AuditEvent.resource_id == oid)
            )
        ).scalar_one()
        assert trail.org_id is None and trail.metadata_["slug"] == org["slug"]
