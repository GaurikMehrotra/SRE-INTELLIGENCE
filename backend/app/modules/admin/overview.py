"""Overview dashboard aggregate: one round of cheap SQL aggregates over the tenant's own rows."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from app.core.db import rows_to_dict
from app.core.deps import TenantContext
from app.modules.actions.models import ActionRequest
from app.modules.admin import service as admin
from app.modules.admin.schemas import OverviewOut
from app.modules.ai import service as ai
from app.modules.alerts.models import Alert
from app.modules.deployments.models import Deployment
from app.modules.incidents.models import Incident
from app.modules.incidents.state_machine import TERMINAL
from app.modules.postmortems.models import FollowUpTask
from app.modules.services.models import Service


async def overview(ctx: TenantContext) -> OverviewOut:
    db, org_id = ctx.db, ctx.org_id
    t = datetime.now(UTC)
    services = rows_to_dict(
        (
            await db.execute(
                select(Service.status, func.count()).where(Service.org_id == org_id).group_by(Service.status)
            )
        ).all()
    )
    services["total"] = sum(services.values())
    open_rows = list(
        (
            await db.execute(
                select(Incident)
                .where(Incident.org_id == org_id, Incident.status.not_in(TERMINAL))
                .order_by(Incident.severity, Incident.started_at.desc())
                .limit(20)
            )
        ).scalars()
    )
    by_sev: dict[str, int] = {}
    for i in open_rows:
        by_sev[i.severity] = by_sev.get(i.severity, 0) + 1
    firing = rows_to_dict(
        (
            await db.execute(
                select(Alert.severity, func.count())
                .where(Alert.org_id == org_id, Alert.status == "firing")
                .group_by(Alert.severity)
            )
        ).all()
    )
    since = t - timedelta(days=30)
    recent = list(
        (
            await db.execute(select(Incident).where(Incident.org_id == org_id, Incident.started_at >= since))
        ).scalars()
    )
    ack = [(i.acknowledged_at - i.detected_at).total_seconds() / 60 for i in recent if i.acknowledged_at]
    res = [(i.resolved_at - i.started_at).total_seconds() / 60 for i in recent if i.resolved_at]
    deploys = (
        await db.execute(
            select(Deployment, Service.name)
            .join(Service, Service.id == Deployment.service_id)
            .where(Deployment.org_id == org_id)
            .order_by(Deployment.started_at.desc())
            .limit(8)
        )
    ).all()
    pending = (
        await db.execute(
            select(func.count()).where(
                ActionRequest.org_id == org_id, ActionRequest.status == "pending_approval"
            )
        )
    ).scalar_one()
    overdue = (
        await db.execute(
            select(func.count()).where(
                FollowUpTask.org_id == org_id,
                FollowUpTask.status.in_(("open", "in_progress")),
                FollowUpTask.due_date < date.today(),
            )
        )
    ).scalar_one()
    st = await ai.status(db, org_id)
    return OverviewOut(
        generated_at=t,
        services=services,
        open_incidents=[
            {
                "id": str(i.id),
                "number": i.number,
                "title": i.title,
                "severity": i.severity,
                "status": i.status,
                "started_at": i.started_at.isoformat(),
            }
            for i in open_rows
        ],
        incidents_by_severity=by_sev,
        alerts_firing=sum(firing.values()),
        alerts_by_severity=firing,
        mtta_minutes_30d=round(sum(ack) / len(ack), 1) if ack else None,
        mttr_minutes_30d=round(sum(res) / len(res), 1) if res else None,
        incidents_30d=len(recent),
        recent_deployments=[
            {
                "id": str(d.id),
                "service": name,
                "version": d.version,
                "previous_version": d.previous_version,
                "status": d.status,
                "started_at": d.started_at.isoformat(),
            }
            for d, name in deploys
        ],
        pending_actions=pending,
        overdue_follow_ups=overdue,
        ai=st.model_dump(mode="json"),
        integrations=await admin.effective_sources(ctx),
    )
