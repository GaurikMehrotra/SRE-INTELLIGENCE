"""Operational CLI. ``python -m app.cli seed-demo`` provisions the demo tenant idempotently.

The demo org mirrors the sandbox environment in docker-compose: real services, real telemetry, fixed
integration ids the demo stack is configured with. Nothing here fabricates incidents or metrics.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import bind_tenant_now, session_scope
from app.core.deps import Principal
from app.core.security import hash_password, hash_token
from app.modules.admin.models import Integration
from app.modules.auth.models import User
from app.modules.orgs import service as orgs
from app.modules.orgs.models import Organization, Team
from app.modules.runbooks.models import Runbook, RunbookService, RunbookVersion
from app.modules.services.models import Service, ServiceDependency

ALERTMANAGER_INTEGRATION_ID = uuid.UUID("00000000-0000-4000-8000-00000000a001")
DEPLOY_INTEGRATION_ID = uuid.UUID("00000000-0000-4000-8000-00000000a002")

TEAMS = [
    ("platform", "Platform", "Gateway, shared data stores"),
    ("commerce", "Commerce", "Orders, payments, inventory"),
    ("growth", "Growth", "Users and notifications"),
]

# name, display, kind, tier, team, health_url, sandbox
SERVICES = [
    ("api-gateway", "API Gateway", "application", 1, "platform", True),
    ("order-service", "Order Service", "application", 1, "commerce", True),
    ("payment-service", "Payment Service", "application", 1, "commerce", True),
    ("user-service", "User Service", "application", 2, "growth", True),
    ("inventory-service", "Inventory Service", "application", 2, "commerce", True),
    ("notification-service", "Notification Service", "application", 3, "growth", True),
    ("partner-api", "Partner API (external)", "external", 2, "commerce", True),
    ("demo-db", "Shop PostgreSQL", "database", 1, "platform", False),
    ("demo-redis", "Shop Redis queue", "queue", 2, "platform", False),
]

EDGES = [
    ("api-gateway", "inventory-service"),
    ("api-gateway", "user-service"),
    ("api-gateway", "order-service"),
    ("order-service", "user-service"),
    ("order-service", "inventory-service"),
    ("order-service", "payment-service"),
    ("order-service", "demo-db"),
    ("order-service", "demo-redis"),
    ("payment-service", "partner-api"),
    ("payment-service", "demo-db"),
    ("user-service", "demo-db"),
    ("inventory-service", "demo-db"),
    ("notification-service", "demo-redis"),
    ("notification-service", "partner-api"),
]

RUNBOOKS = [
    (
        "db-connection-exhaustion",
        "Database connection pool exhaustion",
        ["demo-db", "order-service"],
        "Diagnose and relieve PostgreSQL connection saturation.",
        "## Symptoms\n- `db_connections_saturation` above 0.9\n- Request latency rising on DB-backed services\n\n"
        "## Checks\n1. Compare pool usage per service in the metrics explorer.\n2. Search logs for `db_error` events.\n"
        "3. Look for long-running transactions in traces (CLIENT spans to `demo-db`).\n\n"
        "## Mitigation\n- Restart the offending service (sandbox action `restart_service`).\n"
        "- Roll back a release that changed pool settings.",
    ),
    (
        "payment-partner-outage",
        "Payment partner API outage",
        ["partner-api", "payment-service"],
        "Handle failures of the external payments partner.",
        "## Symptoms\n- `dependency_error_rate` from payment-service to partner-api elevated\n- Checkout errors at gateway\n\n"
        "## Checks\n1. Confirm the partner status page.\n2. Inspect error spans for `partner-api`.\n\n"
        "## Mitigation\n- Communicate degraded checkout.\n- Clear injected sandbox faults if the outage is a chaos experiment.",
    ),
    (
        "bad-deployment-rollback",
        "Rolling back a bad deployment",
        ["order-service", "payment-service", "api-gateway"],
        "Decide whether a recent release caused a regression and roll back.",
        "## Checks\n1. Open the deployment timeline next to the error-rate chart.\n2. Compare error rate before/after the deploy.\n"
        "3. Diff the version label on failing spans.\n\n## Mitigation\n- Approve the `rollback_deployment` action (requires approval).",
    ),
    (
        "high-latency-triage",
        "High latency triage",
        ["api-gateway"],
        "Find the span responsible for p95/p99 regressions.",
        "## Checks\n1. Trace search with min duration > 1s.\n2. Open the waterfall and look for the culprit span.\n"
        "3. Check CPU and dependency latency of the culprit service.",
    ),
]


async def seed_demo() -> None:
    s = get_settings()
    password = s.demo_admin_password.get_secret_value() if s.demo_admin_password else None
    if not password:
        sys.exit("SENTINEL_DEMO_ADMIN_PASSWORD is required for seed-demo")
    t = datetime.now(UTC)
    async with session_scope(bypass_rls=True) as db:
        user = (await db.execute(select(User).where(User.email == s.demo_admin_email))).scalar_one_or_none()
        if user is None:
            user = User(
                email=s.demo_admin_email,
                password_hash=hash_password(password),
                full_name="Demo Administrator",
                email_verified_at=t,
                password_changed_at=t,
            )
            db.add(user)
            await db.flush()
            print(f"created user {s.demo_admin_email}")
        org = (await db.execute(select(Organization).where(Organization.slug == "demo"))).scalar_one_or_none()
        if org is None:
            org = await orgs.create_org(
                db, Principal(kind="user", user=user), "Sentinel Demo", "demo", telemetry_tenant="demo"
            )
            print(f"created org demo ({org.id})")
        else:
            await bind_tenant_now(db, org.id)

        teams: dict[str, Team] = {
            t_.slug: t_ for t_ in (await db.execute(select(Team).where(Team.org_id == org.id))).scalars()
        }
        for slug, name, desc in TEAMS:
            if slug not in teams:
                teams[slug] = Team(org_id=org.id, slug=slug, name=name, description=desc)
                db.add(teams[slug])
        await db.flush()

        svcs = {
            x.name: x for x in (await db.execute(select(Service).where(Service.org_id == org.id))).scalars()
        }
        for name, display, kind, tier, team, sandbox in SERVICES:
            if name in svcs:
                continue
            svcs[name] = Service(
                org_id=org.id,
                name=name,
                display_name=display,
                kind=kind,
                tier=tier,
                environment="demo",
                team_id=teams[team].id,
                is_sandbox=sandbox,
                health_url=f"http://{name}:8000/healthz" if kind == "application" else None,
                tags=["demo"],
                metadata_={},
            )
            db.add(svcs[name])
        await db.flush()

        existing = {
            (d.source_service_id, d.target_service_id)
            for d in (
                await db.execute(select(ServiceDependency).where(ServiceDependency.org_id == org.id))
            ).scalars()
        }
        for src, dst in EDGES:
            key = (svcs[src].id, svcs[dst].id)
            if key not in existing:
                db.add(
                    ServiceDependency(
                        org_id=org.id,
                        source_service_id=key[0],
                        target_service_id=key[1],
                        protocol="sql" if dst == "demo-db" else "redis" if dst == "demo-redis" else "http",
                        discovered_from="manual",
                        first_seen_at=t,
                        last_seen_at=t,
                    )
                )

        for iid, kind, name, token, cfg in (
            (
                ALERTMANAGER_INTEGRATION_ID,
                "alertmanager_webhook",
                "Demo Alertmanager",
                s.demo_alertmanager_token,
                {},
            ),
            (DEPLOY_INTEGRATION_ID, "deployment_webhook", "Demo CI deployments", s.demo_deploy_token, {}),
            (None, "prometheus", "Prometheus", None, {"url": s.prometheus_url}),
            (None, "loki", "Loki", None, {"url": s.loki_url}),
            (None, "tempo", "Tempo", None, {"url": s.tempo_url}),
        ):
            q = select(Integration).where(Integration.org_id == org.id, Integration.name == name)
            integ = (await db.execute(q)).scalar_one_or_none()
            if integ is None:
                integ = Integration(org_id=org.id, kind=kind, name=name, config=cfg, created_by=user.id)
                if iid:
                    integ.id = iid
                db.add(integ)
            if token is not None:
                integ.webhook_token_hash = hash_token(token.get_secret_value())
        await db.flush()

        slugs = set((await db.execute(select(Runbook.slug).where(Runbook.org_id == org.id))).scalars())
        for slug, title, service_names, summary, content in RUNBOOKS:
            if slug in slugs:
                continue
            rb = Runbook(
                org_id=org.id,
                slug=slug,
                title=title,
                summary=summary,
                content=content,
                tags=["demo"],
                created_by=user.id,
                updated_by=user.id,
            )
            db.add(rb)
            await db.flush()
            db.add(
                RunbookVersion(
                    org_id=org.id,
                    runbook_id=rb.id,
                    version=1,
                    title=title,
                    summary=summary,
                    content=content,
                    change_note="Initial version",
                    author_id=user.id,
                    created_at=t,
                )
            )
            for sn in service_names:
                db.add(RunbookService(org_id=org.id, runbook_id=rb.id, service_id=svcs[sn].id))
    print("demo seed complete")


def evaluate_replay(version: str, min_pass_rate: float, output: str | None) -> int:
    """Deterministic replay evaluation without database or stack (used by CI as a regression gate)."""
    import json

    from app.modules.evaluation import dataset, metrics, replay

    ds = dataset.load(version)
    results = []
    for sc in ds.scenarios:
        r = replay.run(sc)
        ok = metrics.passed(
            r.metrics, should_detect=sc.expected.should_detect, should_abstain=sc.expected.should_abstain
        )
        results.append(
            {
                "scenario_id": sc.id,
                "status": "passed" if ok else "failed",
                "category": sc.category,
                "metrics": r.metrics,
                "details": r.details,
            }
        )
        print(f"{'PASS' if ok else 'FAIL'}  {sc.id}")
    summary = metrics.aggregate(results)
    print(json.dumps({k: summary[k] for k in ("scenarios", "passed", "failed", "pass_rate")}))
    if output:
        with open(output, "w") as fh:
            json.dump({"dataset": version, "summary": summary, "results": results}, fh, indent=2, default=str)
    return 0 if (summary["pass_rate"] or 0) >= min_pass_rate else 1


def export_openapi(output: str) -> None:
    """Write the OpenAPI document the frontend client types are generated from."""
    import json

    from app.main import create_app

    with open(output, "w") as fh:
        json.dump(create_app().openapi(), fh, indent=2)
        fh.write("\n")
    print(f"wrote {output}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed-demo", help="Create or update the demo org, services, integrations and runbooks")
    ev = sub.add_parser("evaluate-replay", help="Run the deterministic replay evaluation and print a summary")
    ev.add_argument("--dataset", default="v1")
    ev.add_argument("--min-pass-rate", type=float, default=0.0)
    ev.add_argument("--output", help="write full JSON results to this file")
    oa = sub.add_parser("export-openapi", help="Write the OpenAPI schema (default: ../frontend/openapi.json)")
    oa.add_argument("--output", default="../frontend/openapi.json")
    args = parser.parse_args(argv)
    if args.cmd == "seed-demo":
        asyncio.run(seed_demo())
    elif args.cmd == "evaluate-replay":
        raise SystemExit(evaluate_replay(args.dataset, args.min_pass_rate, args.output))
    elif args.cmd == "export-openapi":
        export_openapi(args.output)


if __name__ == "__main__":
    main()
