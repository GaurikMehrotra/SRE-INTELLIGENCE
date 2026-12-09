from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.audit import service as audit
from app.modules.deployments import service
from app.modules.deployments.schemas import DeploymentIn, DeploymentOut

router = APIRouter(prefix="/orgs/{org_id}/deployments", tags=["deployments"])


@router.get("", response_model=list[DeploymentOut])
async def list_deployments(
    service_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    ctx: TenantContext = require(P.SERVICES_READ),
) -> list[DeploymentOut]:
    return await service.list_deployments(
        ctx.db, ctx.org_id, service_id=service_id, since=since, until=until, limit=limit
    )


@router.post("", response_model=DeploymentOut, status_code=201)
async def create_deployment(
    body: DeploymentIn, ctx: TenantContext = require(P.DEPLOYMENTS_WRITE)
) -> DeploymentOut:
    dep, created = await service.record_deployment(
        ctx.db, ctx.org_id, body, "api" if ctx.principal.kind == "api_key" else "manual"
    )
    if created:
        await audit.record(
            ctx.db,
            "deployment.recorded",
            ctx=ctx,
            resource_type="deployment",
            resource_id=dep.id,
            summary=f"{body.service} {body.version} ({body.status})",
        )
    await ctx.db.commit()
    return (await service.list_deployments(ctx.db, ctx.org_id, limit=1, service_id=dep.service_id))[0]
