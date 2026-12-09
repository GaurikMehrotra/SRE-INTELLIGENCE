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
from app.modules.audit import service as audit
from app.modules.deployments import service as deployments
from app.modules.deployments.schemas import DeploymentIn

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
