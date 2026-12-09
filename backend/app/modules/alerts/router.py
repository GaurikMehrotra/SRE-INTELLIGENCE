from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from app.core.deps import TenantContext, require
from app.core.pagination import Page, PageParams, page_params
from app.core.rbac import P
from app.modules.alerts import engine, service
from app.modules.alerts.schemas import (
    AlertOut,
    AlertRuleIn,
    AlertRuleOut,
    AlertRuleUpdate,
    ManualAlertIn,
    ResolveIn,
    RulePreview,
    SuppressIn,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["alerts"])


@router.get("/alerts", response_model=Page[AlertOut])
async def list_alerts(
    status: list[str] | None = Query(None),
    severity: list[str] | None = Query(None),
    source: list[str] | None = Query(None),
    service_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    q: str | None = Query(None, max_length=100),
    params: PageParams = Depends(page_params),
    ctx: TenantContext = require(P.ALERTS_READ),
) -> Page[AlertOut]:
    items, total = await service.list_alerts(
        ctx,
        params,
        status=status,
        severity=severity,
        service_id=service_id,
        source=source,
        incident_id=incident_id,
        q=q,
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.post("/alerts", response_model=AlertOut, status_code=201)
async def create_alert(body: ManualAlertIn, ctx: TenantContext = require(P.ALERTS_MANAGE)) -> AlertOut:
    out = await service.create_manual(ctx, body)
    await ctx.db.commit()
    return (await service.alert_out(ctx, [out.alert]))[0]


@router.get("/alerts/{alert_id}", response_model=AlertOut)
async def get_alert(alert_id: uuid.UUID, ctx: TenantContext = require(P.ALERTS_READ)) -> AlertOut:
    return (await service.alert_out(ctx, [await service.get_alert(ctx, alert_id)]))[0]


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge(alert_id: uuid.UUID, ctx: TenantContext = require(P.ALERTS_MANAGE)) -> AlertOut:
    a = await service.acknowledge(ctx, alert_id)
    await ctx.db.commit()
    return (await service.alert_out(ctx, [a]))[0]


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
async def resolve(
    alert_id: uuid.UUID, body: ResolveIn, ctx: TenantContext = require(P.ALERTS_MANAGE)
) -> AlertOut:
    a = await service.resolve(ctx, alert_id, body.reason)
    await ctx.db.commit()
    return (await service.alert_out(ctx, [a]))[0]


@router.post("/alerts/{alert_id}/suppress", response_model=AlertOut)
async def suppress(
    alert_id: uuid.UUID, body: SuppressIn, ctx: TenantContext = require(P.ALERTS_MANAGE)
) -> AlertOut:
    a = await service.suppress(ctx, alert_id, body.minutes, body.reason)
    await ctx.db.commit()
    return (await service.alert_out(ctx, [a]))[0]


# --- rules ----------------------------------------------------------------------------------------------
@router.get("/alert-rules", response_model=list[AlertRuleOut])
async def list_rules(ctx: TenantContext = require(P.ALERTS_READ)) -> list[AlertRuleOut]:
    from sqlalchemy import select

    from app.modules.alerts.models import AlertRule

    rules = list(
        (
            await ctx.db.execute(
                select(AlertRule).where(AlertRule.org_id == ctx.org_id).order_by(AlertRule.name)
            )
        ).scalars()
    )
    return await service.rule_out(ctx, rules, with_states=True)


@router.post("/alert-rules", response_model=AlertRuleOut, status_code=201)
async def create_rule(body: AlertRuleIn, ctx: TenantContext = require(P.ALERT_RULES_WRITE)) -> AlertRuleOut:
    rule = await service.create_rule(ctx, body)
    await ctx.db.commit()
    return (await service.rule_out(ctx, [rule]))[0]


@router.get("/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def get_rule(rule_id: uuid.UUID, ctx: TenantContext = require(P.ALERTS_READ)) -> AlertRuleOut:
    return (await service.rule_out(ctx, [await service.get_rule(ctx, rule_id)], with_states=True))[0]


@router.patch("/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def update_rule(
    rule_id: uuid.UUID, body: AlertRuleUpdate, ctx: TenantContext = require(P.ALERT_RULES_WRITE)
) -> AlertRuleOut:
    rule = await service.update_rule(ctx, rule_id, body)
    await ctx.db.commit()
    return (await service.rule_out(ctx, [rule], with_states=True))[0]


@router.delete("/alert-rules/{rule_id}", status_code=204, response_model=None)
async def delete_rule(rule_id: uuid.UUID, ctx: TenantContext = require(P.ALERT_RULES_WRITE)) -> None:
    await service.delete_rule(ctx, rule_id)
    await ctx.db.commit()


@router.post("/alert-rules/{rule_id}/preview", response_model=RulePreview)
async def preview_rule(rule_id: uuid.UUID, ctx: TenantContext = require(P.ALERTS_READ)) -> RulePreview:
    rule = await service.get_rule(ctx, rule_id)
    return RulePreview.model_validate(await engine.preview(ctx.db, ctx.org, rule))
