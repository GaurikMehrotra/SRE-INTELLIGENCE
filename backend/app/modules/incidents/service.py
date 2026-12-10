"""Incident lifecycle, grouping, timeline, notes, evidence and related incidents.

Every state change is deterministic (``state_machine``), audited, and appended to the incident timeline.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import rows_to_dict
from app.core.deps import Principal, TenantContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.metrics import INCIDENTS_CREATED
from app.core.pagination import LIKE_ESCAPE, PageParams, contains_pattern, paginate
from app.core.rbac import P, Role
from app.modules.alerts import severity as sev
from app.modules.alerts.models import Alert
from app.modules.audit import service as audit
from app.modules.incidents import state_machine
from app.modules.incidents.models import (
    OPEN_STATUSES,
    Incident,
    IncidentEvent,
    IncidentEvidence,
    IncidentLink,
    IncidentNote,
    IncidentService,
)
from app.modules.incidents.schemas import (
    AlertBrief,
    EventOut,
    EvidenceIn,
    EvidenceOut,
    EvidenceUpdate,
    HandoverIn,
    IncidentCreate,
    IncidentDetail,
    IncidentOut,
    IncidentServiceOut,
    IncidentUpdate,
    NoteIn,
    NoteOut,
    NoteUpdate,
    RelatedIncident,
    StatusChange,
)
from app.modules.notifications import service as notifications
from app.modules.orgs import service as orgs
from app.modules.orgs.models import Organization
from app.modules.services.models import Service


def now() -> datetime:
    return datetime.now(UTC)


def link_for(inc: Incident) -> str:
    return f"/incidents/{inc.id}"


# ---------------------------------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------------------------------
async def add_event(
    db: AsyncSession,
    inc: Incident,
    kind: str,
    summary: str,
    *,
    principal: Principal | None = None,
    actor_type: str | None = None,
    actor_label: str | None = None,
    data: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> IncidentEvent:
    t = now()
    if principal is not None:
        a_type = "user" if principal.user is not None else "api_key"
        a_id, a_label = principal.actor_id, principal.label
    else:
        a_type, a_id, a_label = actor_type or "system", None, actor_label or "SENTINEL"
    ev = IncidentEvent(
        org_id=inc.org_id,
        incident_id=inc.id,
        occurred_at=occurred_at or t,
        recorded_at=t,
        kind=kind,
        actor_type=a_type,
        actor_id=a_id,
        actor_label=a_label,
        summary=summary,
        data=data or {},
    )
    db.add(ev)
    inc.last_activity_at = t
    return ev


# ---------------------------------------------------------------------------------------------------
# Loading / serialisation
# ---------------------------------------------------------------------------------------------------
async def get_incident(db: AsyncSession, org_id: uuid.UUID, incident_id: uuid.UUID) -> Incident:
    inc = await db.get(Incident, incident_id)
    if inc is None or inc.org_id != org_id:
        raise NotFound("Incident not found")
    return inc


async def _services_for(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[IncidentServiceOut]]:
    out: dict[uuid.UUID, list[IncidentServiceOut]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = await db.execute(
        select(IncidentService, Service)
        .join(Service, Service.id == IncidentService.service_id)
        .where(IncidentService.incident_id.in_(ids))
        .order_by(IncidentService.added_at)
    )
    order = {"primary": 0, "suspected": 1, "impacted": 2}
    for link, svc in rows:
        out[link.incident_id].append(
            IncidentServiceOut(
                service_id=svc.id,
                name=svc.name,
                display_name=svc.display_name or svc.name,
                tier=svc.tier,
                status=svc.status,
                role=link.role,
            )
        )
    for v in out.values():
        v.sort(key=lambda s: (order.get(s.role, 3), s.name))
    return out


async def _alert_counts(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = await db.execute(
        select(Alert.incident_id, func.count()).where(Alert.incident_id.in_(ids)).group_by(Alert.incident_id)
    )
    return {i: int(c) for i, c in rows}


async def to_out(db: AsyncSession, incidents: list[Incident]) -> list[IncidentOut]:
    ids = [i.id for i in incidents]
    services = await _services_for(db, ids)
    counts = await _alert_counts(db, ids)
    labels = await orgs.user_labels(db, {u for i in incidents for u in (i.owner_id, i.commander_id) if u})
    out = []
    for i in incidents:
        o = IncidentOut.model_validate(i)
        o.services = services.get(i.id, [])
        o.alert_count = counts.get(i.id, 0)
        o.owner_label = labels.get(i.owner_id) if i.owner_id else None
        o.commander_label = labels.get(i.commander_id) if i.commander_id else None
        out.append(o)
    return out


def _metrics(inc: Incident) -> dict[str, float | None]:
    def secs(a: datetime | None, b: datetime | None) -> float | None:
        return round((b - a).total_seconds(), 1) if a and b else None

    return {
        "time_to_detect_seconds": secs(inc.started_at, inc.detected_at),
        "time_to_acknowledge_seconds": secs(inc.detected_at, inc.acknowledged_at),
        "time_to_identify_seconds": secs(inc.detected_at, inc.identified_at),
        "time_to_mitigate_seconds": secs(inc.started_at, inc.mitigated_at),
        "time_to_resolve_seconds": secs(inc.started_at, inc.resolved_at),
    }


async def detail(ctx: TenantContext, incident_id: uuid.UUID) -> IncidentDetail:
    from app.modules.postmortems.models import Postmortem

    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    base = (await to_out(ctx.db, [inc]))[0]
    rows = await ctx.db.execute(
        select(Alert, Service.name)
        .outerjoin(Service, Service.id == Alert.service_id)
        .where(Alert.incident_id == inc.id)
        .order_by(Alert.starts_at)
    )
    alerts = [
        AlertBrief(
            id=a.id,
            title=a.title,
            severity=a.severity,
            status=a.status,
            service_name=name or a.labels.get("service"),
            starts_at=a.starts_at,
            last_seen_at=a.last_seen_at,
            occurrence_count=a.occurrence_count,
            source=a.source,
        )
        for a, name in rows
    ]
    has_pm = (
        await ctx.db.execute(select(Postmortem.id).where(Postmortem.incident_id == inc.id))
    ).first() is not None
    return IncidentDetail(
        **base.model_dump(),
        alerts=alerts,
        allowed_transitions=[
            t
            for t in state_machine.allowed_targets(inc.status)
            if ctx.can(state_machine.check(inc.status, t).permission)
        ],
        metrics=_metrics(inc),
        has_postmortem=has_pm,
    )


async def list_incidents(
    ctx: TenantContext,
    params: PageParams,
    *,
    status: list[str] | None = None,
    severity: list[str] | None = None,
    service_id: uuid.UUID | None = None,
    q: str | None = None,
    open_only: bool = False,
    since: datetime | None = None,
) -> tuple[list[IncidentOut], int]:
    stmt: Select[Any] = select(Incident).where(Incident.org_id == ctx.org_id)
    if open_only:
        stmt = stmt.where(Incident.status.in_(OPEN_STATUSES))
    if status:
        stmt = stmt.where(Incident.status.in_(status))
    if severity:
        stmt = stmt.where(Incident.severity.in_(severity))
    if service_id:
        stmt = stmt.where(
            Incident.id.in_(
                select(IncidentService.incident_id).where(IncidentService.service_id == service_id)
            )
        )
    if q:
        term = contains_pattern(q)
        cond: list[Any] = [
            Incident.title.ilike(term, escape=LIKE_ESCAPE),
            Incident.description.ilike(term, escape=LIKE_ESCAPE),
        ]
        if q.strip().lstrip("#").isdigit():
            cond.append(Incident.number == int(q.strip().lstrip("#")))
        stmt = stmt.where(or_(*cond))
    if since:
        stmt = stmt.where(Incident.started_at >= since)
    stmt = stmt.order_by(Incident.started_at.desc())
    rows, total = await paginate(ctx.db, stmt, params)
    return await to_out(ctx.db, rows), total


# ---------------------------------------------------------------------------------------------------
# Creation and grouping
# ---------------------------------------------------------------------------------------------------
async def _link_service(db: AsyncSession, inc: Incident, service_id: uuid.UUID, role: str) -> bool:
    existing = (
        await db.execute(
            select(IncidentService).where(
                IncidentService.incident_id == inc.id, IncidentService.service_id == service_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if role == "primary" and existing.role != "primary":
            existing.role = "primary"
        return False
    db.add(
        IncidentService(
            org_id=inc.org_id, incident_id=inc.id, service_id=service_id, role=role, added_at=now()
        )
    )
    return True


async def _new_incident(
    db: AsyncSession,
    org: Organization,
    *,
    title: str,
    description: str,
    severity: str,
    source: str,
    started_at: datetime,
    created_by: uuid.UUID | None,
    commander_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    customer_impact: bool = False,
    labels: dict[str, Any] | None = None,
) -> Incident:
    t = now()
    inc = Incident(
        org_id=org.id,
        number=await orgs.next_counter(db, org.id, "incident"),
        title=title[:300],
        description=description,
        severity=severity,
        status="triggered",
        source=source,
        commander_id=commander_id,
        team_id=team_id,
        started_at=min(started_at, t),
        detected_at=t,
        last_activity_at=t,
        customer_impact=customer_impact,
        labels=labels or {},
        created_by=created_by,
    )
    db.add(inc)
    await db.flush()
    INCIDENTS_CREATED.labels(source).inc()
    return inc


async def _after_create(db: AsyncSession, org: Organization, inc: Incident, trigger: str) -> None:
    """Notify responders and schedule the first correlation run (after commit)."""
    roles = [Role.OWNER.value, Role.ADMIN.value, Role.INCIDENT_COMMANDER.value, Role.SRE_ENGINEER.value]
    await notifications.notify_roles(
        db,
        org.id,
        roles,
        "incident.created",
        f"INC-{inc.number} {inc.severity}: {inc.title}",
        "A new incident needs an owner.",
        link_for(inc),
        email=inc.severity in ("SEV-1", "SEV-2"),
    )
    if orgs.incident_policy(org).auto_correlate:
        from app.modules.correlation import service as correlation

        await correlation.schedule(db, org.id, inc, trigger=trigger, requested_by=None)


async def create_incident(ctx: TenantContext, body: IncidentCreate) -> Incident:
    await orgs.ensure_member(ctx.db, ctx.org_id, body.commander_id)
    await orgs.ensure_team(ctx.db, ctx.org_id, body.team_id)
    services = []
    for sid in dict.fromkeys(body.service_ids):
        svc = await ctx.db.get(Service, sid)
        if svc is None or svc.org_id != ctx.org_id:
            raise ValidationFailed("Unknown service", details={"service_id": str(sid)})
        services.append(svc)
    inc = await _new_incident(
        ctx.db,
        ctx.org,
        title=body.title,
        description=body.description,
        severity=body.severity,
        source="api" if ctx.principal.kind == "api_key" else "manual",
        started_at=body.started_at or now(),
        created_by=ctx.user_id,
        commander_id=body.commander_id,
        team_id=body.team_id,
        customer_impact=body.customer_impact,
        labels=body.labels,
    )
    for i, svc in enumerate(services):
        await _link_service(ctx.db, inc, svc.id, "primary" if i == 0 else "impacted")
    if ctx.user_id:
        inc.owner_id = ctx.user_id
    await add_event(
        ctx.db,
        inc,
        "created",
        f"Incident declared manually ({body.severity})",
        principal=ctx.principal,
        data={"services": [s.name for s in services]},
        occurred_at=inc.detected_at,
    )
    if inc.started_at < inc.detected_at:
        await add_event(ctx.db, inc, "impact_started", "Reported impact start", occurred_at=inc.started_at)
    await audit.record(
        ctx.db,
        "incident.created",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number} {inc.title}",
    )
    await _after_create(ctx.db, ctx.org, inc, "incident_created")
    return inc


async def find_group(
    db: AsyncSession, org: Organization, service_id: uuid.UUID | None, at: datetime
) -> Incident | None:
    """DOMAIN_RULES §5.1: open incident touching the service or a direct neighbour, active within the window."""
    if service_id is None:
        return None
    from app.modules.services import service as services

    candidates = {service_id} | await services.neighbours(db, org.id, {service_id})
    window = timedelta(minutes=orgs.incident_policy(org).grouping_window_minutes)
    stmt = (
        select(Incident)
        .join(IncidentService, IncidentService.incident_id == Incident.id)
        .where(
            Incident.org_id == org.id,
            Incident.status.in_(OPEN_STATUSES),
            IncidentService.service_id.in_(candidates),
            Incident.last_activity_at >= at - window,
        )
        .order_by(Incident.last_activity_at.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalars().first()


async def attach_alert(
    db: AsyncSession, inc: Incident, alert: Alert, *, principal: Principal | None = None
) -> None:
    alert.incident_id = inc.id
    alert.group_key = f"inc:{inc.id}"
    if alert.service_id:
        await _link_service(db, inc, alert.service_id, "impacted")
    await add_event(
        db,
        inc,
        "alert_linked",
        f"Alert linked: {alert.title} ({alert.severity})",
        principal=principal,
        data={"alert_id": str(alert.id), "severity": alert.severity, "source": alert.source},
        occurred_at=alert.starts_at,
    )
    if inc.status not in ("resolved", "closed"):
        await escalate_severity(db, inc, alert.severity, f"Linked alert {alert.title} is {alert.severity}")


async def escalate_severity(db: AsyncSession, inc: Incident, candidate: str, reason: str) -> bool:
    """Automatic severity changes only ever escalate (DOMAIN_RULES §4)."""
    if sev.rank(candidate) >= sev.rank(inc.severity):
        return False
    old = inc.severity
    inc.severity = candidate
    await add_event(
        db,
        inc,
        "severity_changed",
        f"Severity escalated {old} → {candidate}: {reason}",
        data={"from": old, "to": candidate},
    )
    return True


async def group_alert(
    db: AsyncSession, org: Organization, alert: Alert, *, auto_incident: bool
) -> Incident | None:
    """Attach a new alert to an existing incident, create one, or leave it standalone."""
    inc = await find_group(db, org, alert.service_id, alert.received_at)
    if inc is not None:
        await attach_alert(db, inc, alert)
        return inc
    policy = orgs.incident_policy(org)
    if auto_incident and sev.rank(alert.severity) <= sev.rank(policy.auto_create_min_severity):
        svc = await db.get(Service, alert.service_id) if alert.service_id else None
        inc = await _new_incident(
            db,
            org,
            title=alert.title,
            description=alert.description,
            severity=alert.severity,
            source="alert",
            started_at=alert.starts_at,
            created_by=None,
            team_id=svc.team_id if svc else None,
            labels={k: str(v) for k, v in alert.labels.items() if k in ("service", "alertname", "signal")},
        )
        if svc is not None:
            await _link_service(db, inc, svc.id, "primary")
        await add_event(
            db,
            inc,
            "created",
            f"Incident opened automatically from alert ({alert.severity})",
            data={"alert_id": str(alert.id), "severity_reasons": alert.severity_reasons},
            occurred_at=inc.detected_at,
        )
        if inc.started_at < inc.detected_at:
            await add_event(db, inc, "impact_started", "Earliest alert evidence", occurred_at=inc.started_at)
        alert.incident_id = inc.id
        alert.group_key = f"inc:{inc.id}"
        await add_event(
            db,
            inc,
            "alert_linked",
            f"Alert linked: {alert.title} ({alert.severity})",
            data={"alert_id": str(alert.id), "severity": alert.severity, "source": alert.source},
            occurred_at=alert.starts_at,
        )
        await audit.record(
            db,
            "incident.created",
            org_id=org.id,
            actor_type="system",
            actor_label="SENTINEL detection",
            resource_type="incident",
            resource_id=inc.id,
            summary=f"INC-{inc.number} {inc.title} (from alert)",
        )
        await _after_create(db, org, inc, "incident_created")
        return inc
    alert.group_key = f"svc:{alert.labels.get('service') or alert.service_id or 'none'}"
    return None


# ---------------------------------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------------------------------
def _ensure_mutable(inc: Incident) -> None:
    if inc.status == "closed":
        raise Conflict("Closed incidents are read-only", code="incident_closed")


async def update_incident(ctx: TenantContext, incident_id: uuid.UUID, body: IncidentUpdate) -> Incident:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    changes = body.model_dump(exclude_unset=True)
    if "team_id" in changes:
        await orgs.ensure_team(ctx.db, ctx.org_id, changes["team_id"])
    changed = [k for k, v in changes.items() if getattr(inc, k) != v]
    for k in changed:
        setattr(inc, k, changes[k])
    if changed:
        await add_event(
            ctx.db,
            inc,
            "updated",
            f"Updated {', '.join(changed)}",
            principal=ctx.principal,
            data={"fields": changed},
        )
        await audit.record(
            ctx.db,
            "incident.updated",
            ctx=ctx,
            resource_type="incident",
            resource_id=inc.id,
            summary=f"INC-{inc.number}: {', '.join(changed)}",
        )
    return inc


async def change_status(ctx: TenantContext, incident_id: uuid.UUID, body: StatusChange) -> Incident:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    check = state_machine.check(inc.status, body.status)
    if not check.allowed:
        raise Conflict(
            check.reason or "Transition not allowed",
            code="invalid_transition",
            details={
                "from": inc.status,
                "to": body.status,
                "allowed": state_machine.allowed_targets(inc.status),
            },
        )
    ctx.require(check.permission)
    t = now()
    if check.needs_resolution_summary:
        summary = (body.resolution_summary or inc.resolution_summary or "").strip()
        if len(summary) < 10:
            raise ValidationFailed(
                "A resolution summary (≥10 characters) is required to resolve",
                code="resolution_summary_required",
            )
        inc.resolution_summary = summary
        inc.resolved_at = t
        inc.mitigated_at = inc.mitigated_at or t
    if check.needs_reason and len(body.reason.strip()) < 3:
        raise ValidationFailed("A reason is required to reopen an incident", code="reason_required")
    if body.status == "closed":
        policy = orgs.incident_policy(ctx.org)
        if inc.severity in policy.require_postmortem_severities:
            from app.modules.postmortems.models import Postmortem

            pm_status = (
                await ctx.db.execute(select(Postmortem.status).where(Postmortem.incident_id == inc.id))
            ).scalar_one_or_none()
            if pm_status not in ("approved", "published"):
                raise Conflict(
                    f"{inc.severity} incidents need an approved postmortem before closing",
                    code="postmortem_required",
                    details={"postmortem_status": pm_status},
                )
        inc.closed_at = t
    if body.status == "acknowledged":
        inc.acknowledged_at = inc.acknowledged_at or t
        if inc.owner_id is None and ctx.user_id:
            inc.owner_id = ctx.user_id
    if body.status in ("investigating", "identified", "monitoring") and inc.acknowledged_at is None:
        inc.acknowledged_at = t  # any responder activity counts as acknowledgement for MTTA
        if inc.owner_id is None and ctx.user_id:
            inc.owner_id = ctx.user_id
    if body.status == "identified":
        inc.identified_at = inc.identified_at or t
    if body.status == "monitoring":
        inc.mitigated_at = inc.mitigated_at or t
    if check.is_reopen:
        inc.resolved_at = None
    old = inc.status
    inc.status = body.status
    text_ = f"Status {old} → {body.status}"
    if body.reason.strip():
        text_ += f": {body.reason.strip()}"
    await add_event(
        ctx.db,
        inc,
        "status_changed",
        text_,
        principal=ctx.principal,
        data={"from": old, "to": body.status, "reason": body.reason},
    )
    await audit.record(
        ctx.db,
        f"incident.{'reopened' if check.is_reopen else 'status_changed'}",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number} {text_}",
    )
    return inc


async def change_severity(ctx: TenantContext, incident_id: uuid.UUID, severity: str, reason: str) -> Incident:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    if inc.severity == severity:
        raise Conflict(f"Incident is already {severity}", code="no_change")
    old = inc.severity
    inc.severity = severity
    await add_event(
        ctx.db,
        inc,
        "severity_changed",
        f"Severity {old} → {severity}: {reason}",
        principal=ctx.principal,
        data={"from": old, "to": severity, "reason": reason},
    )
    await audit.record(
        ctx.db,
        "incident.severity_changed",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number} {old} → {severity}",
        metadata={"reason": reason},
    )
    return inc


async def set_person(
    ctx: TenantContext, incident_id: uuid.UUID, field: str, user_id: uuid.UUID | None
) -> Incident:
    assert field in ("owner_id", "commander_id")
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    await orgs.ensure_member(ctx.db, ctx.org_id, user_id)
    label = (await orgs.user_labels(ctx.db, {user_id})).get(user_id, "nobody") if user_id else "nobody"
    role = "Owner" if field == "owner_id" else "Incident commander"
    setattr(inc, field, user_id)
    await add_event(
        ctx.db,
        inc,
        "assigned" if field == "owner_id" else "commander_changed",
        f"{role} set to {label}",
        principal=ctx.principal,
        data={field: str(user_id) if user_id else None},
    )
    await audit.record(
        ctx.db,
        f"incident.{'assigned' if field == 'owner_id' else 'commander_changed'}",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number}: {role} → {label}",
    )
    if user_id and user_id != ctx.user_id:
        await notifications.notify(
            ctx.db,
            ctx.org_id,
            [user_id],
            "incident.assigned",
            f"You are now {role.lower()} of INC-{inc.number}",
            inc.title,
            link_for(inc),
        )
    return inc


async def handover(ctx: TenantContext, incident_id: uuid.UUID, body: HandoverIn) -> Incident:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    await orgs.ensure_member(ctx.db, ctx.org_id, body.to_user_id)
    ctx.db.add(
        IncidentNote(
            org_id=ctx.org_id,
            incident_id=inc.id,
            author_id=ctx.user_id,
            kind="handover",
            body=body.summary,
            pinned=True,
            evidence_refs=[],
        )
    )
    previous = inc.owner_id
    inc.owner_id = body.to_user_id
    label = (await orgs.user_labels(ctx.db, {body.to_user_id})).get(body.to_user_id, "")
    await add_event(
        ctx.db,
        inc,
        "handover",
        f"Handed over to {label}",
        principal=ctx.principal,
        data={"from": str(previous) if previous else None, "to": str(body.to_user_id)},
    )
    await audit.record(
        ctx.db,
        "incident.handover",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number} handed over to {label}",
    )
    await notifications.notify(
        ctx.db,
        ctx.org_id,
        [body.to_user_id],
        "incident.handover",
        f"INC-{inc.number} was handed over to you",
        body.summary[:500],
        link_for(inc),
    )
    return inc


async def escalate(
    db: AsyncSession, org_id: uuid.UUID, inc: Incident, reason: str, principal: Principal | None = None
) -> Incident:
    inc.escalation_level += 1
    await add_event(
        db,
        inc,
        "escalation",
        f"Escalated to level {inc.escalation_level}: {reason}",
        principal=principal,
        data={"level": inc.escalation_level, "reason": reason},
    )
    await audit.record(
        db,
        "incident.escalated",
        principal=principal,
        org_id=org_id,
        actor_type=None if principal else "system",
        resource_type="incident",
        resource_id=inc.id,
        summary=f"INC-{inc.number} level {inc.escalation_level}: {reason}",
    )
    await notifications.notify_roles(
        db,
        org_id,
        [Role.OWNER.value, Role.ADMIN.value, Role.INCIDENT_COMMANDER.value],
        "incident.escalated",
        f"INC-{inc.number} escalated (level {inc.escalation_level})",
        reason,
        link_for(inc),
        email=inc.severity in ("SEV-1", "SEV-2"),
    )
    return inc


async def check_escalations(db: AsyncSession, org: Organization) -> int:
    """Beat job (DOMAIN_RULES §7): un-acknowledged incidents past the ack timeout escalate one level per timeout."""
    timeout = timedelta(minutes=orgs.incident_policy(org).ack_timeout_minutes)
    t = now()
    rows = (
        await db.execute(select(Incident).where(Incident.org_id == org.id, Incident.status == "triggered"))
    ).scalars()
    n = 0
    for inc in rows:
        due_level = int((t - inc.detected_at) / timeout)
        if due_level > inc.escalation_level:
            await escalate(
                db, org.id, inc, f"Not acknowledged within {int(timeout.total_seconds() // 60)} minutes"
            )
            n += 1
    return n


# ---------------------------------------------------------------------------------------------------
# Notes, timeline, services
# ---------------------------------------------------------------------------------------------------
async def list_notes(ctx: TenantContext, incident_id: uuid.UUID) -> list[NoteOut]:
    await get_incident(ctx.db, ctx.org_id, incident_id)
    notes = list(
        (
            await ctx.db.execute(
                select(IncidentNote)
                .where(IncidentNote.incident_id == incident_id)
                .order_by(IncidentNote.created_at)
            )
        ).scalars()
    )
    labels = await orgs.user_labels(ctx.db, {n.author_id for n in notes if n.author_id})
    out = []
    for n in notes:
        o = NoteOut.model_validate(n)
        o.author_label = labels.get(n.author_id, "") if n.author_id else "Removed user"
        out.append(o)
    return out


async def add_note(ctx: TenantContext, incident_id: uuid.UUID, body: NoteIn) -> IncidentNote:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    if body.evidence_refs:
        known = set(
            (
                await ctx.db.execute(
                    select(IncidentEvidence.ref).where(IncidentEvidence.incident_id == inc.id)
                )
            ).scalars()
        )
        unknown = [r for r in body.evidence_refs if r not in known]
        if unknown:
            raise ValidationFailed("Unknown evidence references", details={"refs": unknown})
    note = IncidentNote(
        org_id=ctx.org_id,
        incident_id=inc.id,
        author_id=ctx.user_id,
        kind=body.kind,
        body=body.body,
        pinned=body.pinned,
        evidence_refs=body.evidence_refs,
    )
    ctx.db.add(note)
    await ctx.db.flush()
    await add_event(
        ctx.db,
        inc,
        f"{body.kind}_added",
        body.body[:280],
        principal=ctx.principal,
        data={"note_id": str(note.id)},
    )
    return note


async def update_note(
    ctx: TenantContext, incident_id: uuid.UUID, note_id: uuid.UUID, body: NoteUpdate
) -> IncidentNote:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    note = await ctx.db.get(IncidentNote, note_id)
    if note is None or note.incident_id != inc.id:
        raise NotFound("Note not found")
    if body.body is not None:
        if note.author_id != ctx.user_id:
            raise Forbidden("Only the author can edit a note")
        note.body = body.body
    if body.pinned is not None:
        note.pinned = body.pinned
    return note


async def delete_note(ctx: TenantContext, incident_id: uuid.UUID, note_id: uuid.UUID) -> None:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    note = await ctx.db.get(IncidentNote, note_id)
    if note is None or note.incident_id != inc.id:
        raise NotFound("Note not found")
    if note.author_id != ctx.user_id and not ctx.can(P.INCIDENTS_COMMAND):
        raise Forbidden("Only the author or an incident commander can delete a note")
    await ctx.db.delete(note)
    await add_event(
        ctx.db,
        inc,
        "note_deleted",
        "A note was deleted",
        principal=ctx.principal,
        data={"note_id": str(note_id)},
    )
    await audit.record(ctx.db, "incident.note_deleted", ctx=ctx, resource_type="incident", resource_id=inc.id)


async def timeline(ctx: TenantContext, incident_id: uuid.UUID) -> list[EventOut]:
    await get_incident(ctx.db, ctx.org_id, incident_id)
    rows = await ctx.db.execute(
        select(IncidentEvent)
        .where(IncidentEvent.incident_id == incident_id)
        .order_by(IncidentEvent.occurred_at, IncidentEvent.recorded_at)
    )
    return [EventOut.model_validate(e) for e in rows.scalars()]


async def add_service(ctx: TenantContext, incident_id: uuid.UUID, service_id: uuid.UUID, role: str) -> None:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    svc = await ctx.db.get(Service, service_id)
    if svc is None or svc.org_id != ctx.org_id:
        raise NotFound("Service not found")
    if await _link_service(ctx.db, inc, svc.id, role):
        await add_event(
            ctx.db,
            inc,
            "service_added",
            f"{svc.name} marked as {role}",
            principal=ctx.principal,
            data={"service_id": str(svc.id), "role": role},
        )


async def remove_service(ctx: TenantContext, incident_id: uuid.UUID, service_id: uuid.UUID) -> None:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    link = (
        await ctx.db.execute(
            select(IncidentService).where(
                IncidentService.incident_id == inc.id, IncidentService.service_id == service_id
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise NotFound("Service is not linked to this incident")
    svc = await ctx.db.get(Service, service_id)
    await ctx.db.delete(link)
    await add_event(
        ctx.db,
        inc,
        "service_removed",
        f"{svc.name if svc else service_id} removed",
        principal=ctx.principal,
        data={"service_id": str(service_id)},
    )


async def incident_service_names(db: AsyncSession, incident_id: uuid.UUID) -> list[tuple[Service, str]]:
    rows = await db.execute(
        select(Service, IncidentService.role)
        .join(IncidentService, IncidentService.service_id == Service.id)
        .where(IncidentService.incident_id == incident_id)
    )
    return [(s, r) for s, r in rows]


# ---------------------------------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------------------------------
async def next_evidence_ref(db: AsyncSession, incident_id: uuid.UUID) -> str:
    refs = (
        await db.execute(select(IncidentEvidence.ref).where(IncidentEvidence.incident_id == incident_id))
    ).scalars()
    nums = [int(r[1:]) for r in refs if r.startswith("E") and r[1:].isdigit()]
    return f"E{(max(nums) if nums else 0) + 1}"


async def evidence_out(db: AsyncSession, items: list[IncidentEvidence]) -> list[EvidenceOut]:
    ids = {e.service_id for e in items if e.service_id}
    names = {}
    if ids:
        names = rows_to_dict(
            (await db.execute(select(Service.id, Service.name).where(Service.id.in_(ids)))).all()
        )
    out = []
    for e in items:
        o = EvidenceOut.model_validate(e)
        o.service_name = names.get(e.service_id) if e.service_id else None
        out.append(o)
    return out


def _ref_key(ref: str) -> int:
    return int(ref[1:]) if ref[1:].isdigit() else 0


async def list_evidence(ctx: TenantContext, incident_id: uuid.UUID) -> list[EvidenceOut]:
    await get_incident(ctx.db, ctx.org_id, incident_id)
    items = list(
        (
            await ctx.db.execute(select(IncidentEvidence).where(IncidentEvidence.incident_id == incident_id))
        ).scalars()
    )
    items.sort(key=lambda e: _ref_key(e.ref))
    return await evidence_out(ctx.db, items)


async def add_evidence(ctx: TenantContext, incident_id: uuid.UUID, body: EvidenceIn) -> IncidentEvidence:
    from app.core.redaction import redact_value

    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    _ensure_mutable(inc)
    if body.service_id:
        svc = await ctx.db.get(Service, body.service_id)
        if svc is None or svc.org_id != ctx.org_id:
            raise ValidationFailed("Unknown service")
    import hashlib
    import json

    fp = hashlib.sha256(
        json.dumps(["manual", body.kind, body.title, body.data], sort_keys=True, default=str).encode()
    ).hexdigest()[:32]
    if (
        await ctx.db.execute(
            select(IncidentEvidence.id).where(
                IncidentEvidence.incident_id == inc.id, IncidentEvidence.fingerprint == fp
            )
        )
    ).first():
        raise Conflict("This evidence is already attached", code="duplicate_evidence")
    ev = IncidentEvidence(
        org_id=ctx.org_id,
        incident_id=inc.id,
        ref=await next_evidence_ref(ctx.db, inc.id),
        kind=body.kind,
        source="manual",
        title=body.title,
        summary=redact_value(body.summary),
        service_id=body.service_id,
        occurred_at=body.occurred_at,
        query=body.query,
        data=redact_value(body.data),
        score=0.0,
        fingerprint=fp,
        pinned=body.pinned,
        added_by_type="user",
        added_by=ctx.principal.actor_id,
        collected_at=now(),
    )
    ctx.db.add(ev)
    await ctx.db.flush()
    await add_event(
        ctx.db,
        inc,
        "evidence_added",
        f"[{ev.ref}] {body.title}",
        principal=ctx.principal,
        data={"evidence_id": str(ev.id), "ref": ev.ref},
    )
    return ev


async def update_evidence(
    ctx: TenantContext, incident_id: uuid.UUID, evidence_id: uuid.UUID, body: EvidenceUpdate
) -> IncidentEvidence:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    ev = await ctx.db.get(IncidentEvidence, evidence_id)
    if ev is None or ev.incident_id != inc.id:
        raise NotFound("Evidence not found")
    if body.pinned is not None:
        ev.pinned = body.pinned
    if body.flags is not None:
        ev.flags = sorted(set(body.flags))
        await add_event(
            ctx.db,
            inc,
            "evidence_flagged",
            f"[{ev.ref}] flagged {', '.join(ev.flags) or 'clear'}",
            principal=ctx.principal,
            data={"ref": ev.ref, "flags": ev.flags},
        )
    return ev


# ---------------------------------------------------------------------------------------------------
# Related incidents
# ---------------------------------------------------------------------------------------------------
_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "with", "service", "high", "rate", "from", "alert", "incident"}


def _tokens(text_: str) -> set[str]:
    return {w for w in _WORD.findall(text_.lower()) if w not in _STOP}


async def related(ctx: TenantContext, incident_id: uuid.UUID, limit: int = 10) -> list[RelatedIncident]:
    """Deterministic similarity: shared services (Jaccard), shared alert signals and title tokens."""
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    mine = {s.id for s, _ in await incident_service_names(ctx.db, inc.id)}
    my_signals = set(
        (
            await ctx.db.execute(
                select(Alert.signal).where(Alert.incident_id == inc.id, Alert.signal.is_not(None))
            )
        ).scalars()
    )
    my_tokens = _tokens(inc.title)
    links = {
        r.related_incident_id
        for r in (
            await ctx.db.execute(select(IncidentLink).where(IncidentLink.incident_id == inc.id))
        ).scalars()
    }
    others = list(
        (
            await ctx.db.execute(
                select(Incident)
                .where(
                    Incident.org_id == ctx.org_id,
                    Incident.id != inc.id,
                    Incident.started_at >= inc.started_at - timedelta(days=180),
                )
                .order_by(Incident.started_at.desc())
                .limit(300)
            )
        ).scalars()
    )
    if not others:
        return []
    svc_map: dict[uuid.UUID, set[uuid.UUID]] = {o.id: set() for o in others}
    for iid, sid in (
        await ctx.db.execute(
            select(IncidentService.incident_id, IncidentService.service_id).where(
                IncidentService.incident_id.in_(list(svc_map))
            )
        )
    ).all():
        svc_map[iid].add(sid)
    sig_map: dict[uuid.UUID, set[str]] = {o.id: set() for o in others}
    for iid, s in (
        await ctx.db.execute(
            select(Alert.incident_id, Alert.signal).where(
                Alert.incident_id.in_(list(svc_map)), Alert.signal.is_not(None)
            )
        )
    ).all():
        sig_map[iid].add(s)
    scored = []
    for o in others:
        reasons = []
        s_services = svc_map[o.id]
        jac = len(mine & s_services) / len(mine | s_services) if (mine | s_services) else 0.0
        if jac:
            reasons.append(f"{len(mine & s_services)} shared service(s)")
        shared_sig = my_signals & sig_map[o.id]
        if shared_sig:
            reasons.append(f"same signals: {', '.join(sorted(str(x) for x in shared_sig))}")
        tok = _tokens(o.title)
        tj = len(my_tokens & tok) / len(my_tokens | tok) if (my_tokens | tok) else 0.0
        if tj >= 0.2:
            reasons.append("similar title")
        score = 0.6 * jac + 0.25 * (1.0 if shared_sig else 0.0) + 0.15 * tj
        if o.id in links:
            reasons.insert(0, "linked manually")
            score = max(score, 1.0)
        if score >= 0.2:
            scored.append(
                RelatedIncident(
                    id=o.id,
                    number=o.number,
                    title=o.title,
                    severity=o.severity,
                    status=o.status,
                    started_at=o.started_at,
                    score=round(score, 3),
                    reasons=reasons,
                    linked=o.id in links,
                )
            )
    scored.sort(key=lambda r: (-r.score, -r.started_at.timestamp()))
    return scored[:limit]


async def link_related(
    ctx: TenantContext, incident_id: uuid.UUID, related_id: uuid.UUID, reason: str
) -> None:
    inc = await get_incident(ctx.db, ctx.org_id, incident_id)
    other = await get_incident(ctx.db, ctx.org_id, related_id)
    if inc.id == other.id:
        raise ValidationFailed("An incident cannot be related to itself")
    for a, b in ((inc.id, other.id), (other.id, inc.id)):
        exists = (
            await ctx.db.execute(
                select(IncidentLink.id).where(
                    IncidentLink.incident_id == a, IncidentLink.related_incident_id == b
                )
            )
        ).first()
        if not exists:
            ctx.db.add(
                IncidentLink(
                    org_id=ctx.org_id,
                    incident_id=a,
                    related_incident_id=b,
                    reason=reason,
                    created_by=ctx.user_id,
                    created_at=now(),
                )
            )
    await add_event(
        ctx.db,
        inc,
        "related_linked",
        f"Linked to INC-{other.number}",
        principal=ctx.principal,
        data={"incident_id": str(other.id)},
    )


def counts_by(items: list[str]) -> dict[str, int]:
    return dict(Counter(items))
