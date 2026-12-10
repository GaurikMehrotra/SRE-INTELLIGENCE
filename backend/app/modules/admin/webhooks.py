"""Inbound webhooks (deployments, Alertmanager, generic alerts). Authenticated per integration token."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.db import bind_tenant_now, set_session_tenant
from app.core.deps import DB, request_meta
from app.core.errors import NotFound, Unauthorized
from app.core.security import constant_time_equals, hash_token
from app.modules.admin.models import Integration
from app.modules.alerts import ingest, severity
from app.modules.alerts.schemas import AlertmanagerPayload, GenericAlertBatch, GenericAlertIn, IngestResult
from app.modules.audit import service as audit
from app.modules.deployments import service as deployments
from app.modules.deployments.schemas import DeploymentIn
from app.modules.orgs.models import Organization

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def authenticate(
    db: AsyncSession, request: Request, integration_id: uuid.UUID, kind: str
) -> Integration:
    """Resolve the integration (bypassing RLS only for this lookup), verify token, bind tenant."""
    await ratelimit.enforce(f"webhook:{integration_id}", 600, 60, "webhook calls")
    set_session_tenant(db, None, bypass_rls=True)
    row = (
        await db.execute(
            select(
                Integration.org_id, Integration.kind, Integration.enabled, Integration.webhook_token_hash
            ).where(Integration.id == integration_id)
        )
    ).first()
    await db.rollback()  # end the bypass transaction before touching tenant data
    if row is None or row.kind != kind or not row.enabled or not row.webhook_token_hash:
        raise NotFound("Unknown webhook")
    header = request.headers.get("authorization", "")
    token = (
        header[7:].strip()
        if header.lower().startswith("bearer ")
        else request.headers.get("x-sentinel-token", "")
    )
    if not token or not constant_time_equals(hash_token(token), row.webhook_token_hash):
        raise Unauthorized("Invalid webhook token")
    await bind_tenant_now(db, row.org_id)
    integ = await db.get(Integration, integration_id)
    if integ is None:
        raise NotFound("Unknown webhook")
    integ.last_received_at = datetime.now(UTC)
    return integ


@router.post("/deployments/{integration_id}", status_code=202)
async def deployment_webhook(
    integration_id: uuid.UUID, body: DeploymentIn, request: Request, db: DB
) -> dict[str, Any]:
    integ = await authenticate(db, request, integration_id, "deployment_webhook")
    dep, created = await deployments.record_deployment(db, integ.org_id, body, "webhook")
    if created:
        meta = request_meta(request)
        await audit.record(
            db,
            "deployment.received",
            org_id=integ.org_id,
            actor_type="system",
            actor_label=f"webhook:{integ.name}",
            resource_type="deployment",
            resource_id=dep.id,
            summary=f"{body.service} {body.version} ({body.status}) via webhook",
            metadata={"ip": meta.ip, "external_id": body.external_id},
        )
    await db.commit()
    return {"deployment_id": str(dep.id), "created": created}


# --- alerts -----------------------------------------------------------------------------------------------
async def _org(db: AsyncSession, integ: Integration) -> Organization:
    org = await db.get(Organization, integ.org_id)
    if org is None or org.status != "active":
        raise NotFound("Unknown webhook")
    return org


def _result() -> dict[str, Any]:
    return {"received": 0, "created": 0, "deduplicated": 0, "resolved": 0, "ignored": 0, "incidents": []}


async def _apply(
    db: AsyncSession,
    org: Organization,
    sig: ingest.AlertSignal,
    firing: bool,
    ends_at: datetime | None,
    res: dict[str, Any],
) -> None:
    res["received"] += 1
    if not firing:
        if await ingest.resolve_by_signal(db, org, sig, ends_at):
            res["resolved"] += 1
        else:
            res["ignored"] += 1
        return
    out = await ingest.ingest(db, org, sig)
    res["created" if out.created else "deduplicated"] += 1
    if out.created and out.incident_id and str(out.incident_id) not in res["incidents"]:
        res["incidents"].append(str(out.incident_id))


@router.post("/alertmanager/{integration_id}", response_model=IngestResult, status_code=202)
async def alertmanager_webhook(
    integration_id: uuid.UUID, body: AlertmanagerPayload, request: Request, db: DB
) -> IngestResult:
    integ = await authenticate(db, request, integration_id, "alertmanager_webhook")
    org = await _org(db, integ)
    res = _result()
    for a in body.alerts:
        tenant = a.labels.get("sentinel_tenant")
        if tenant and tenant != org.telemetry_tenant:
            res["received"] += 1
            res["ignored"] += 1  # never ingest another tenant's alerts through this token
            continue
        name = a.labels.get("alertname", "alert")
        sig = ingest.AlertSignal(
            source="alertmanager",
            key=name,
            title=a.annotations.get("summary") or name,
            description=a.annotations.get("description", ""),
            base_severity=severity.from_label(a.labels.get("severity")),
            service_name=a.labels.get("service"),
            signal=a.labels.get("signal"),
            labels={k: v for k, v in a.labels.items() if k != "sentinel_tenant"},
            annotations={**a.annotations, **({"generator_url": a.generatorURL} if a.generatorURL else {})},
            starts_at=a.startsAt,
            auto_incident=a.labels.get("sentinel_auto_incident", "true").lower() != "false",
        )
        ends = a.endsAt if a.endsAt and a.endsAt.year > 1 else None
        await _apply(db, org, sig, a.status == "firing", ends, res)
    await db.commit()
    return IngestResult(**res)


@router.post("/alerts/{integration_id}", response_model=IngestResult, status_code=202)
async def generic_alert_webhook(
    integration_id: uuid.UUID, body: GenericAlertIn | GenericAlertBatch, request: Request, db: DB
) -> IngestResult:
    integ = await authenticate(db, request, integration_id, "alert_webhook")
    org = await _org(db, integ)
    res = _result()
    for a in body.alerts if isinstance(body, GenericAlertBatch) else [body]:
        sig = ingest.AlertSignal(
            source="webhook",
            key=a.dedup_key or a.title,
            title=a.title,
            description=a.description,
            base_severity=severity.from_label(a.severity),
            service_name=a.service,
            labels=a.labels,
            starts_at=a.starts_at,
            auto_incident=a.auto_create_incident,
        )
        await _apply(db, org, sig, a.status == "firing", a.ends_at, res)
    await db.commit()
    return IngestResult(**res)
