from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.audit import service as audit
from app.modules.correlation import service
from app.modules.correlation.schemas import CorrelationRunOut
from app.modules.incidents import service as incidents

router = APIRouter(prefix="/orgs/{org_id}/incidents/{incident_id}", tags=["correlation"])


@router.post("/correlate", response_model=CorrelationRunOut, status_code=202)
async def correlate(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> CorrelationRunOut:
    inc = await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    run = await service.schedule(ctx.db, ctx.org_id, inc, trigger="manual", requested_by=ctx.user_id)
    await incidents.add_event(
        ctx.db,
        inc,
        "correlation_requested",
        "Correlation run requested",
        principal=ctx.principal,
        data={"run_id": str(run.id)},
    )
    await audit.record(
        ctx.db, "incident.correlation_requested", ctx=ctx, resource_type="incident", resource_id=inc.id
    )
    await ctx.db.commit()
    return CorrelationRunOut.model_validate(run)


@router.get("/correlation", response_model=CorrelationRunOut)
async def latest(incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)) -> CorrelationRunOut:
    return CorrelationRunOut.model_validate(await service.latest(ctx, incident_id))


@router.get("/correlation/runs", response_model=list[CorrelationRunOut])
async def runs(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> list[CorrelationRunOut]:
    return [CorrelationRunOut.model_validate(r) for r in await service.list_runs(ctx, incident_id)]
