from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import after_commit
from app.core.deps import TenantContext
from app.core.errors import Conflict, NotFound
from app.modules.correlation import analysis, engine
from app.modules.correlation.models import CorrelationRun
from app.modules.incidents.models import Incident


def _window(inc: Incident) -> tuple[datetime, datetime]:
    t = datetime.now(UTC)
    end = min(t, (inc.resolved_at + timedelta(minutes=10)) if inc.resolved_at else t)
    return analysis.window_for(inc.started_at, end, before=engine.BEFORE, max_span=engine.MAX_SPAN)


async def schedule(
    db: AsyncSession, org_id: uuid.UUID, inc: Incident, *, trigger: str, requested_by: uuid.UUID | None
) -> CorrelationRun:
    """Create a queued run and enqueue the worker once the surrounding transaction commits."""
    active = (
        await db.execute(
            select(CorrelationRun.id).where(
                CorrelationRun.incident_id == inc.id, CorrelationRun.status.in_(("queued", "running"))
            )
        )
    ).first()
    if active and trigger == "manual":
        raise Conflict("A correlation run is already in progress", code="correlation_running")
    start, end = _window(inc)
    run = CorrelationRun(
        org_id=org_id,
        incident_id=inc.id,
        status="queued",
        trigger=trigger,
        requested_by=requested_by,
        started_at=datetime.now(UTC),
        window_start=start,
        window_end=end,
    )
    db.add(run)
    await db.flush()
    run_id = str(run.id)

    def _enqueue() -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("sentinel.correlation.run", args=[str(org_id), run_id])

    after_commit(db, _enqueue)
    return run


async def latest(ctx: TenantContext, incident_id: uuid.UUID) -> CorrelationRun:
    run = (
        (
            await ctx.db.execute(
                select(CorrelationRun)
                .where(CorrelationRun.org_id == ctx.org_id, CorrelationRun.incident_id == incident_id)
                .order_by(CorrelationRun.started_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if run is None:
        raise NotFound("No correlation run for this incident yet")
    return run


async def latest_succeeded(db: AsyncSession, incident_id: uuid.UUID) -> CorrelationRun | None:
    return (
        (
            await db.execute(
                select(CorrelationRun)
                .where(CorrelationRun.incident_id == incident_id, CorrelationRun.status == "succeeded")
                .order_by(CorrelationRun.started_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def list_runs(ctx: TenantContext, incident_id: uuid.UUID) -> list[CorrelationRun]:
    return list(
        (
            await ctx.db.execute(
                select(CorrelationRun)
                .where(CorrelationRun.org_id == ctx.org_id, CorrelationRun.incident_id == incident_id)
                .order_by(CorrelationRun.started_at.desc())
                .limit(20)
            )
        ).scalars()
    )
