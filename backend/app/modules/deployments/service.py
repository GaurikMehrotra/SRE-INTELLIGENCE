"""Deployment / change events (API, CI webhook, demo controller)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.modules.deployments.models import Deployment
from app.modules.deployments.schemas import DeploymentIn, DeploymentOut
from app.modules.services.models import Service


def now() -> datetime:
    return datetime.now(UTC)


async def record_deployment(
    db: AsyncSession, org_id: uuid.UUID, body: DeploymentIn, source: str
) -> tuple[Deployment, bool]:
    """Create (or idempotently return) a deployment. Returns (deployment, created)."""
    if body.external_id:
        existing = (
            await db.execute(
                select(Deployment).where(
                    Deployment.org_id == org_id, Deployment.external_id == body.external_id
                )
            )
        ).scalar_one_or_none()
        if existing:
            return existing, False
    svc = (
        await db.execute(select(Service).where(Service.org_id == org_id, Service.name == body.service))
    ).scalar_one_or_none()
    if svc is None:
        raise ValidationFailed(f"Unknown service '{body.service}'; register it first", code="unknown_service")
    started = body.started_at or now()
    if started > now() + timedelta(minutes=5):
        raise ValidationFailed("started_at is in the future (check the sender's clock)", code="clock_skew")
    dep = Deployment(
        org_id=org_id,
        service_id=svc.id,
        version=body.version,
        previous_version=body.previous_version or svc.current_version,
        environment=body.environment,
        status=body.status,
        deployed_by=body.deployed_by,
        commit_sha=body.commit_sha,
        change_summary=body.change_summary,
        source=source,
        external_id=body.external_id,
        started_at=started,
        finished_at=body.finished_at,
    )
    db.add(dep)
    if body.status == "succeeded":
        svc.current_version = body.version
    await db.flush()
    return dep, True


async def list_deployments(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    service_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 100,
) -> list[DeploymentOut]:
    stmt = (
        select(Deployment, Service.name)
        .join(Service, Service.id == Deployment.service_id)
        .where(Deployment.org_id == org_id)
    )
    if service_id:
        stmt = stmt.where(Deployment.service_id == service_id)
    if since:
        stmt = stmt.where(Deployment.started_at >= since)
    if until:
        stmt = stmt.where(Deployment.started_at <= until)
    rows = (await db.execute(stmt.order_by(Deployment.started_at.desc()).limit(limit))).all()
    out = []
    for d, name in rows:
        o = DeploymentOut.model_validate(d)
        o.service_name = name
        out.append(o)
    return out
