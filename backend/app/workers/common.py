"""Helpers shared by periodic engine tasks: per-tenant fan-out under RLS."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select

from app.core.db import session_scope
from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.modules.orgs.models import Organization

log = get_logger(__name__)


async def active_org_ids() -> list[uuid.UUID]:
    """The only cross-tenant read a worker performs: the list of active org ids."""
    async with session_scope(bypass_rls=True) as db:
        return list(
            (await db.execute(select(Organization.id).where(Organization.status == "active"))).scalars()
        )


async def for_each_org(job: Callable[[Any, Organization], Awaitable[Any]], name: str) -> dict[str, Any]:
    """Run ``job(db, org)`` per tenant in its own RLS-bound transaction; one tenant failing never stops others."""
    results: dict[str, Any] = {}
    for org_id in await active_org_ids():
        try:
            async with session_scope(org_id=org_id) as db:
                org = await db.get(Organization, org_id)
                if org is None:
                    continue
                results[str(org_id)] = await job(db, org)
        except UpstreamUnavailable as exc:
            log.warning("periodic_job_skipped", job=name, org_id=str(org_id), reason=str(exc))
            results[str(org_id)] = {"skipped": str(exc)}
        except Exception as exc:
            log.exception("periodic_job_failed", job=name, org_id=str(org_id), error=str(exc))
            results[str(org_id)] = {"error": str(exc)}
    return results
