from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.core.deps import TenantContext, require
from app.core.errors import NotFound
from app.core.rbac import P
from app.modules.runbooks import service
from app.modules.runbooks.service import (
    LinkIn,
    Recommendation,
    RunbookIn,
    RunbookOut,
    RunbookUpdate,
    VersionOut,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["runbooks"])


@router.get("/runbooks", response_model=list[RunbookOut])
async def list_runbooks(
    q: str | None = Query(None, max_length=200),
    service_id: uuid.UUID | None = None,
    include_archived: bool = False,
    ctx: TenantContext = require(P.RUNBOOKS_READ),
) -> list[RunbookOut]:
    return await service.list_runbooks(ctx, q=q, service_id=service_id, include_archived=include_archived)


@router.post("/runbooks", response_model=RunbookOut, status_code=201)
async def create_runbook(body: RunbookIn, ctx: TenantContext = require(P.RUNBOOKS_WRITE)) -> RunbookOut:
    rb = await service.create(ctx, body)
    await ctx.db.commit()
    return (await service.to_out(ctx, [rb]))[0]


@router.get("/runbooks/{runbook_id}", response_model=RunbookOut)
async def get_runbook(runbook_id: uuid.UUID, ctx: TenantContext = require(P.RUNBOOKS_READ)) -> RunbookOut:
    return (await service.to_out(ctx, [await service.get_runbook(ctx, runbook_id)]))[0]


@router.patch("/runbooks/{runbook_id}", response_model=RunbookOut)
async def update_runbook(
    runbook_id: uuid.UUID, body: RunbookUpdate, ctx: TenantContext = require(P.RUNBOOKS_WRITE)
) -> RunbookOut:
    rb = await service.update(ctx, runbook_id, body)
    await ctx.db.commit()
    return (await service.to_out(ctx, [rb]))[0]


@router.delete("/runbooks/{runbook_id}", status_code=204, response_model=None)
async def archive_runbook(runbook_id: uuid.UUID, ctx: TenantContext = require(P.RUNBOOKS_WRITE)) -> None:
    await service.archive(ctx, runbook_id)
    await ctx.db.commit()


@router.get("/runbooks/{runbook_id}/versions", response_model=list[VersionOut])
async def versions(runbook_id: uuid.UUID, ctx: TenantContext = require(P.RUNBOOKS_READ)) -> list[VersionOut]:
    return await service.versions(ctx, runbook_id)


@router.get("/runbooks/{runbook_id}/versions/{n}", response_model=VersionOut)
async def version(runbook_id: uuid.UUID, n: int, ctx: TenantContext = require(P.RUNBOOKS_READ)) -> VersionOut:
    for v in await service.versions(ctx, runbook_id):
        if v.version == n:
            return v
    raise NotFound("Version not found")


@router.get("/incidents/{incident_id}/runbooks", response_model=list[Recommendation])
async def incident_runbooks(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.RUNBOOKS_READ)
) -> list[Recommendation]:
    return await service.recommend(ctx, incident_id)


@router.post("/incidents/{incident_id}/runbooks", response_model=list[Recommendation], status_code=201)
async def link_runbook(
    incident_id: uuid.UUID, body: LinkIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> list[Recommendation]:
    await service.link(ctx, incident_id, body)
    await ctx.db.commit()
    return await service.recommend(ctx, incident_id)
