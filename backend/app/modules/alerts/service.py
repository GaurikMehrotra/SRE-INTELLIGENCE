from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, or_, select

from app.core.db import rows_to_dict
from app.core.deps import TenantContext
from app.core.errors import Conflict, NotFound, QuotaExceeded, ValidationFailed
from app.core.pagination import LIKE_ESCAPE, PageParams, contains_pattern, paginate
from app.modules.alerts import engine, ingest
from app.modules.alerts.models import Alert, AlertRule, AlertRuleState
from app.modules.alerts.schemas import (
    AlertOut,
    AlertRuleIn,
    AlertRuleOut,
    AlertRuleUpdate,
    ManualAlertIn,
    RuleStateOut,
)
from app.modules.audit import service as audit
from app.modules.incidents.models import Incident
from app.modules.orgs.models import OrgQuota
from app.modules.services.models import Service
from app.modules.telemetry import catalog


# --- rules ------------------------------------------------------------------------------------------------
async def _service_names(ctx: TenantContext) -> dict[uuid.UUID, str]:
    return rows_to_dict(
        (await ctx.db.execute(select(Service.id, Service.name).where(Service.org_id == ctx.org_id))).all()
    )


async def get_rule(ctx: TenantContext, rule_id: uuid.UUID) -> AlertRule:
    rule = await ctx.db.get(AlertRule, rule_id)
    if rule is None or rule.org_id != ctx.org_id:
        raise NotFound("Alert rule not found")
    return rule


async def rule_out(
    ctx: TenantContext, rules: list[AlertRule], *, with_states: bool = False
) -> list[AlertRuleOut]:
    names = await _service_names(ctx)
    states: dict[uuid.UUID, list[AlertRuleState]] = {}
    if with_states and rules:
        rows = (
            await ctx.db.execute(
                select(AlertRuleState).where(AlertRuleState.rule_id.in_([r.id for r in rules]))
            )
        ).scalars()
        states = engine.group_states_by_rule(list(rows))
    out = []
    for r in rules:
        o = AlertRuleOut.model_validate(r)
        o.service_name = names.get(r.service_id) if r.service_id else None
        o.promql = catalog.build(
            r.signal,
            tenant_label="sentinel_tenant",
            tenant=ctx.org.telemetry_tenant,
            services=[o.service_name] if o.service_name else None,
            window_seconds=r.window_seconds,
        )
        o.states = sorted(
            (
                RuleStateOut(
                    service_id=s.service_id,
                    service_name=names.get(s.service_id, "?"),
                    state=s.state,
                    last_value=s.last_value,
                    pending_since=s.pending_since,
                    firing_since=s.firing_since,
                    last_evaluated_at=s.last_evaluated_at,
                )
                for s in states.get(r.id, [])
            ),
            key=lambda s: ({"firing": 0, "pending": 1}.get(s.state, 2), s.service_name),
        )
        out.append(o)
    return out


async def _check_service(ctx: TenantContext, service_id: uuid.UUID | None) -> None:
    if service_id is None:
        return
    svc = await ctx.db.get(Service, service_id)
    if svc is None or svc.org_id != ctx.org_id:
        raise ValidationFailed("Unknown service", details={"service_id": str(service_id)})


def _check_threshold(signal: str, comparator: str, threshold: float) -> None:
    unit = catalog.SIGNALS[signal].unit
    if unit == "ratio" and not 0 <= threshold <= 1 and signal != "request_rate_drop":
        raise ValidationFailed("Ratio thresholds must be between 0 and 1", details={"threshold": threshold})
    if threshold < 0:
        raise ValidationFailed("Threshold must not be negative")


async def create_rule(ctx: TenantContext, body: AlertRuleIn) -> AlertRule:
    await _check_service(ctx, body.service_id)
    _check_threshold(body.signal, body.comparator, body.threshold)
    quota = await ctx.db.get(OrgQuota, ctx.org_id)
    count = (await ctx.db.execute(select(func.count()).where(AlertRule.org_id == ctx.org_id))).scalar_one()
    if quota and count >= quota.max_alert_rules:
        raise QuotaExceeded(f"Alert rule limit reached ({quota.max_alert_rules})")
    rule = AlertRule(org_id=ctx.org_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(rule)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "alert_rule.created",
        ctx=ctx,
        resource_type="alert_rule",
        resource_id=rule.id,
        summary=rule.name,
        metadata=body.model_dump(mode="json"),
    )
    return rule


async def update_rule(ctx: TenantContext, rule_id: uuid.UUID, body: AlertRuleUpdate) -> AlertRule:
    rule = await get_rule(ctx, rule_id)
    changes = body.model_dump(exclude_unset=True)
    if "service_id" in changes:
        await _check_service(ctx, changes["service_id"])
    for k, v in changes.items():
        if (
            k in ("signal", "comparator", "threshold", "name", "severity", "window_seconds", "for_seconds")
            and v is None
        ):
            continue
        setattr(rule, k, v)
    _check_threshold(rule.signal, rule.comparator, rule.threshold)
    if {"signal", "service_id", "comparator", "threshold", "window_seconds"} & set(changes):
        # definition changed: restart state machines (open alerts resolve on the next clear evaluations)
        for st in (
            await ctx.db.execute(select(AlertRuleState).where(AlertRuleState.rule_id == rule.id))
        ).scalars():
            if st.state == "pending":
                st.state, st.pending_since = "ok", None
    await audit.record(
        ctx.db,
        "alert_rule.updated",
        ctx=ctx,
        resource_type="alert_rule",
        resource_id=rule.id,
        summary=rule.name,
        metadata=body.model_dump(mode="json", exclude_unset=True),
    )
    return rule


async def delete_rule(ctx: TenantContext, rule_id: uuid.UUID) -> None:
    rule = await get_rule(ctx, rule_id)
    open_alerts = (
        await ctx.db.execute(select(Alert).where(Alert.rule_id == rule.id, Alert.status != "resolved"))
    ).scalars()
    for a in open_alerts:
        await ingest.resolve(ctx.db, a, by=ctx.user_id, reason="alert rule deleted")
    await ctx.db.delete(rule)
    await audit.record(
        ctx.db,
        "alert_rule.deleted",
        ctx=ctx,
        resource_type="alert_rule",
        resource_id=rule_id,
        summary=rule.name,
    )


# --- alerts -----------------------------------------------------------------------------------------------
async def get_alert(ctx: TenantContext, alert_id: uuid.UUID) -> Alert:
    a = await ctx.db.get(Alert, alert_id)
    if a is None or a.org_id != ctx.org_id:
        raise NotFound("Alert not found")
    return a


async def alert_out(ctx: TenantContext, alerts: list[Alert]) -> list[AlertOut]:
    names = await _service_names(ctx)
    inc_ids = {a.incident_id for a in alerts if a.incident_id}
    numbers = {}
    if inc_ids:
        numbers = rows_to_dict(
            (await ctx.db.execute(select(Incident.id, Incident.number).where(Incident.id.in_(inc_ids)))).all()
        )
    out = []
    for a in alerts:
        o = AlertOut.model_validate(a)
        o.service_name = names.get(a.service_id) if a.service_id else a.labels.get("service")
        o.incident_number = numbers.get(a.incident_id) if a.incident_id else None
        out.append(o)
    return out


async def list_alerts(
    ctx: TenantContext,
    params: PageParams,
    *,
    status: list[str] | None,
    severity: list[str] | None,
    service_id: uuid.UUID | None,
    source: list[str] | None,
    incident_id: uuid.UUID | None,
    q: str | None,
) -> tuple[list[AlertOut], int]:
    stmt: Select[Any] = select(Alert).where(Alert.org_id == ctx.org_id)
    if status:
        stmt = stmt.where(Alert.status.in_(status))
    if severity:
        stmt = stmt.where(Alert.severity.in_(severity))
    if service_id:
        stmt = stmt.where(Alert.service_id == service_id)
    if source:
        stmt = stmt.where(Alert.source.in_(source))
    if incident_id:
        stmt = stmt.where(Alert.incident_id == incident_id)
    if q:
        term = contains_pattern(q)
        stmt = stmt.where(
            or_(
                Alert.title.ilike(term, escape=LIKE_ESCAPE), Alert.description.ilike(term, escape=LIKE_ESCAPE)
            )
        )
    stmt = stmt.order_by(Alert.last_seen_at.desc())
    rows, total = await paginate(ctx.db, stmt, params)
    return await alert_out(ctx, rows), total


async def acknowledge(ctx: TenantContext, alert_id: uuid.UUID) -> Alert:
    a = await get_alert(ctx, alert_id)
    if a.status == "resolved":
        raise Conflict("Alert is already resolved", code="alert_resolved")
    if a.status == "acknowledged":
        return a
    a.status, a.acknowledged_by, a.acknowledged_at = "acknowledged", ctx.user_id, datetime.now(UTC)
    await audit.record(
        ctx.db, "alert.acknowledged", ctx=ctx, resource_type="alert", resource_id=a.id, summary=a.title
    )
    return a


async def resolve(ctx: TenantContext, alert_id: uuid.UUID, reason: str) -> Alert:
    a = await get_alert(ctx, alert_id)
    if not await ingest.resolve(ctx.db, a, by=ctx.user_id, reason=reason):
        raise Conflict("Alert is already resolved", code="alert_resolved")
    if a.rule_id:  # reset the rule state so a still-breaching signal re-fires deliberately
        st = (
            await ctx.db.execute(select(AlertRuleState).where(AlertRuleState.alert_id == a.id))
        ).scalar_one_or_none()
        if st is not None:
            st.state, st.alert_id, st.pending_since, st.firing_since, st.clear_count = (
                "ok",
                None,
                None,
                None,
                0,
            )
    await audit.record(
        ctx.db,
        "alert.resolved",
        ctx=ctx,
        resource_type="alert",
        resource_id=a.id,
        summary=a.title,
        metadata={"reason": reason},
    )
    return a


async def suppress(ctx: TenantContext, alert_id: uuid.UUID, minutes: int, reason: str) -> Alert:
    a = await get_alert(ctx, alert_id)
    if a.status == "resolved":
        raise Conflict("Alert is already resolved", code="alert_resolved")
    a.status, a.suppressed_until = "suppressed", datetime.now(UTC) + timedelta(minutes=minutes)
    await audit.record(
        ctx.db,
        "alert.suppressed",
        ctx=ctx,
        resource_type="alert",
        resource_id=a.id,
        summary=f"{a.title} for {minutes} min",
        metadata={"reason": reason},
    )
    return a


async def create_manual(ctx: TenantContext, body: ManualAlertIn) -> ingest.Outcome:
    if body.service_id:
        await _check_service(ctx, body.service_id)
    source = "simulated" if body.simulated else "manual"
    title = (
        f"[SIMULATED] {body.title}"
        if body.simulated and not body.title.startswith("[SIMULATED]")
        else body.title
    )
    out = await ingest.ingest(
        ctx.db,
        ctx.org,
        ingest.AlertSignal(
            source=source,
            key=f"{source}:{uuid.uuid4()}",  # every manual alert is distinct
            title=title,
            description=body.description,
            base_severity=body.severity,
            service_id=body.service_id,
            labels={**body.labels, **({"simulated": "true"} if body.simulated else {})},
            auto_incident=body.auto_create_incident,
        ),
    )
    await audit.record(
        ctx.db,
        f"alert.{source}_created",
        ctx=ctx,
        resource_type="alert",
        resource_id=out.alert.id,
        summary=title,
    )
    return out
