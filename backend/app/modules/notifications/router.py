from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.deps import Tenant
from app.core.errors import Forbidden
from app.modules.notifications import service

router = APIRouter(prefix="/orgs/{org_id}/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


class ReadIn(BaseModel):
    ids: list[uuid.UUID] | None = Field(None, max_length=500)


def _uid(ctx: Tenant) -> uuid.UUID:
    if ctx.user_id is None:
        raise Forbidden("Notifications belong to users, not API keys")
    return ctx.user_id


@router.get("", response_model=NotificationList)
async def list_notifications(
    ctx: Tenant, unread_only: bool = False, limit: int = Query(50, ge=1, le=200)
) -> NotificationList:
    items, unread = await service.list_for_user(
        ctx.db, ctx.org_id, _uid(ctx), unread_only=unread_only, limit=limit
    )
    return NotificationList(items=[NotificationOut.model_validate(n) for n in items], unread=unread)


@router.post("/read")
async def mark_read(body: ReadIn, ctx: Tenant) -> dict[str, int]:
    n = await service.mark_read(ctx.db, ctx.org_id, _uid(ctx), body.ids)
    await ctx.db.commit()
    return {"updated": n}
