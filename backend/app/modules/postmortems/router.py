from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.postmortems import service
from app.modules.postmortems.schemas import (
    FollowUpIn,
    FollowUpOut,
    FollowUpUpdate,
    PostmortemCreate,
    PostmortemOut,
    PostmortemUpdate,
    ReviewIn,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["postmortems"])


@router.get("/postmortems", response_model=list[PostmortemOut])
async def list_postmortems(
    status: str | None = None, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> list[PostmortemOut]:
    return await service.list_pms(ctx, status)


@router.post("/incidents/{incident_id}/postmortem", response_model=PostmortemOut, status_code=201)
async def create_postmortem(
    incident_id: uuid.UUID, body: PostmortemCreate, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)
) -> PostmortemOut:
    pm = await service.create(ctx, incident_id, body.use_ai)
    await ctx.db.commit()
    return await service.to_out(ctx, pm)


@router.get("/incidents/{incident_id}/postmortem", response_model=PostmortemOut)
async def incident_postmortem(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> PostmortemOut:
    from sqlalchemy import select

    from app.core.errors import NotFound
    from app.modules.postmortems.models import Postmortem

    pm = (
        await ctx.db.execute(
            select(Postmortem).where(Postmortem.org_id == ctx.org_id, Postmortem.incident_id == incident_id)
        )
    ).scalar_one_or_none()
    if pm is None:
        raise NotFound("No postmortem for this incident")
    return await service.to_out(ctx, pm)


@router.get("/postmortems/{pm_id}", response_model=PostmortemOut)
async def get_postmortem(pm_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)) -> PostmortemOut:
    return await service.to_out(ctx, await service.get_pm(ctx, pm_id))


@router.patch("/postmortems/{pm_id}", response_model=PostmortemOut)
async def update_postmortem(
    pm_id: uuid.UUID, body: PostmortemUpdate, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)
) -> PostmortemOut:
    pm = await service.update(ctx, pm_id, body)
    await ctx.db.commit()
    return await service.to_out(ctx, pm)


@router.post("/postmortems/{pm_id}/submit", response_model=PostmortemOut)
async def submit(pm_id: uuid.UUID, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)) -> PostmortemOut:
    pm = await service.submit(ctx, pm_id)
    await ctx.db.commit()
    return await service.to_out(ctx, pm)


@router.post("/postmortems/{pm_id}/review", response_model=PostmortemOut)
async def review(
    pm_id: uuid.UUID, body: ReviewIn, ctx: TenantContext = require(P.POSTMORTEMS_APPROVE)
) -> PostmortemOut:
    pm = await service.review(ctx, pm_id, body.decision, body.comment)
    await ctx.db.commit()
    return await service.to_out(ctx, pm)


@router.post("/postmortems/{pm_id}/publish", response_model=PostmortemOut)
async def publish(pm_id: uuid.UUID, ctx: TenantContext = require(P.POSTMORTEMS_APPROVE)) -> PostmortemOut:
    pm = await service.publish(ctx, pm_id)
    await ctx.db.commit()
    return await service.to_out(ctx, pm)


@router.get("/postmortems/{pm_id}/export")
async def export(
    pm_id: uuid.UUID,
    format: Literal["markdown", "json"] = Query("markdown"),
    ctx: TenantContext = require(P.INCIDENTS_READ),
) -> Response:
    o = await service.to_out(ctx, await service.get_pm(ctx, pm_id))
    name = f"postmortem-INC-{o.incident_number}"
    if format == "json":
        return Response(
            service.to_json(o),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{name}.json"'},
        )
    return Response(
        service.to_markdown(o),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.md"'},
    )


@router.get("/follow-ups", response_model=list[FollowUpOut])
async def list_follow_ups(
    status: list[str] | None = Query(None),
    owner_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    overdue: bool = False,
    ctx: TenantContext = require(P.INCIDENTS_READ),
) -> list[FollowUpOut]:
    return await service.list_follow_ups(
        ctx, status=status, owner_id=owner_id, incident_id=incident_id, overdue=overdue
    )


@router.post("/follow-ups", response_model=FollowUpOut, status_code=201)
async def create_follow_up(
    body: FollowUpIn, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)
) -> FollowUpOut:
    f = await service.create_follow_up(ctx, body)
    await ctx.db.commit()
    return (await service.follow_up_out(ctx, [f]))[0]


@router.patch("/follow-ups/{follow_up_id}", response_model=FollowUpOut)
async def update_follow_up(
    follow_up_id: uuid.UUID, body: FollowUpUpdate, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)
) -> FollowUpOut:
    f = await service.update_follow_up(ctx, follow_up_id, body)
    await ctx.db.commit()
    return (await service.follow_up_out(ctx, [f]))[0]


@router.delete("/follow-ups/{follow_up_id}", status_code=204, response_model=None)
async def delete_follow_up(
    follow_up_id: uuid.UUID, ctx: TenantContext = require(P.POSTMORTEMS_WRITE)
) -> None:
    await service.delete_follow_up(ctx, follow_up_id)
    await ctx.db.commit()
