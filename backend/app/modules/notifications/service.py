"""In-app notifications (plus optional e-mail for SEV-1/2 escalations)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import enqueue_email
from app.modules.auth.models import User
from app.modules.notifications.models import Notification
from app.modules.orgs.models import Membership


async def notify(
    db: AsyncSession,
    org_id: uuid.UUID,
    user_ids: Iterable[uuid.UUID],
    kind: str,
    title: str,
    body: str = "",
    link: str | None = None,
    *,
    email: bool = False,
) -> int:
    ids = {u for u in user_ids if u}
    t = datetime.now(UTC)
    for uid in ids:
        db.add(
            Notification(
                org_id=org_id, user_id=uid, kind=kind, title=title[:300], body=body, link=link, created_at=t
            )
        )
    if email and ids:
        rows = await db.execute(select(User.email).where(User.id.in_(ids), User.is_active.is_(True)))
        for (addr,) in rows:
            enqueue_email(addr, f"[SENTINEL] {title}", f"{body}\n\n{link or ''}")
    return len(ids)


async def members_with_roles(db: AsyncSession, org_id: uuid.UUID, roles: Iterable[str]) -> list[uuid.UUID]:
    rows = await db.execute(
        select(Membership.user_id).where(Membership.org_id == org_id, Membership.role.in_(list(roles)))
    )
    return list(rows.scalars())


async def notify_roles(
    db: AsyncSession,
    org_id: uuid.UUID,
    roles: Iterable[str],
    kind: str,
    title: str,
    body: str = "",
    link: str | None = None,
    *,
    email: bool = False,
) -> int:
    return await notify(
        db, org_id, await members_with_roles(db, org_id, roles), kind, title, body, link, email=email
    )


async def list_for_user(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, *, unread_only: bool, limit: int
) -> tuple[list[Notification], int]:
    q = select(Notification).where(Notification.org_id == org_id, Notification.user_id == user_id)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    items = list((await db.execute(q.order_by(Notification.created_at.desc()).limit(limit))).scalars())
    unread = (
        await db.execute(
            select(func.count()).where(
                Notification.org_id == org_id, Notification.user_id == user_id, Notification.read_at.is_(None)
            )
        )
    ).scalar_one()
    return items, int(unread)


async def mark_read(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, ids: list[uuid.UUID] | None
) -> int:
    stmt = update(Notification).where(
        Notification.org_id == org_id, Notification.user_id == user_id, Notification.read_at.is_(None)
    )
    if ids:
        stmt = stmt.where(Notification.id.in_(ids))
    res = await db.execute(stmt.values(read_at=datetime.now(UTC)))
    return res.rowcount or 0
