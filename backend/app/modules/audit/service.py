"""Audit trail writer and search."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Principal, TenantContext
from app.modules.audit.models import AuditEvent


def _actor(principal: Principal | None, actor_type: str | None) -> tuple[str, uuid.UUID | None, str]:
    if principal is None:
        return actor_type or "system", None, "SENTINEL"
    return principal.kind, principal.actor_id, principal.label


async def record(
    db: AsyncSession,
    action: str,
    *,
    ctx: TenantContext | None = None,
    principal: Principal | None = None,
    org_id: uuid.UUID | None = None,
    actor_type: str | None = None,
    actor_label: str | None = None,
    resource_type: str = "",
    resource_id: Any = None,
    summary: str = "",
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an audit event in the caller's transaction."""
    principal = principal or (ctx.principal if ctx else None)
    a_type, a_id, a_label = _actor(principal, actor_type)
    if actor_type and principal is None:
        a_type = actor_type
    meta = principal.meta if principal else None
    event = AuditEvent(
        org_id=org_id or (ctx.org_id if ctx else None),
        actor_type=a_type,
        actor_id=a_id,
        actor_label=actor_label or a_label,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        summary=summary,
        metadata_=metadata or {},
        ip_address=meta.ip if meta else None,
        user_agent=meta.user_agent if meta else None,
        request_id=meta.request_id if meta else None,
        created_at=datetime.now(UTC),
    )
    db.add(event)
    return event
