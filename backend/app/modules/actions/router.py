from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from app.core.deps import TenantContext, require
from app.core.pagination import Page, PageParams, page_params
from app.core.rbac import P
from app.modules.actions import catalog, service
from app.modules.actions.schemas import ActionOut, ActionProposal, ReviewIn

router = APIRouter(prefix="/orgs/{org_id}", tags=["actions"])


@router.get("/action-catalog")
async def action_catalog(ctx: TenantContext = require(P.INCIDENTS_READ)) -> list[dict[str, object]]:
    return [spec.as_dict() for spec in catalog.CATALOG.values()]


@router.get("/actions", response_model=Page[ActionOut])
async def list_actions(
    incident_id: uuid.UUID | None = None,
    status: list[str] | None = Query(None),
    category: str | None = None,
    params: PageParams = Depends(page_params),
    ctx: TenantContext = require(P.INCIDENTS_READ),
) -> Page[ActionOut]:
    items, total = await service.list_actions(
        ctx, params, incident_id=incident_id, status=status, category=category
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.post("/actions", response_model=ActionOut, status_code=201)
async def propose(body: ActionProposal, ctx: TenantContext = require(P.INCIDENTS_READ)) -> ActionOut:
    a = await service.propose(ctx, body)  # permission depends on the action category (checked inside)
    await ctx.db.commit()
    return service.to_out(ctx, [a])[0]


@router.get("/actions/{action_id}", response_model=ActionOut)
async def get_action(action_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)) -> ActionOut:
    return service.to_out(ctx, [await service.get_action(ctx, action_id)])[0]


@router.post("/actions/{action_id}/approve", response_model=ActionOut)
async def approve(
    action_id: uuid.UUID, body: ReviewIn, ctx: TenantContext = require(P.ACTIONS_APPROVE)
) -> ActionOut:
    a = await service.approve(ctx, action_id, body.comment)
    await ctx.db.commit()
    return service.to_out(ctx, [a])[0]


@router.post("/actions/{action_id}/reject", response_model=ActionOut)
async def reject(
    action_id: uuid.UUID, body: ReviewIn, ctx: TenantContext = require(P.ACTIONS_APPROVE)
) -> ActionOut:
    a = await service.reject(ctx, action_id, body.comment)
    await ctx.db.commit()
    return service.to_out(ctx, [a])[0]


@router.post("/actions/{action_id}/cancel", response_model=ActionOut)
async def cancel(action_id: uuid.UUID, ctx: TenantContext = require(P.ACTIONS_PROPOSE)) -> ActionOut:
    a = await service.cancel(ctx, action_id)
    await ctx.db.commit()
    return service.to_out(ctx, [a])[0]
