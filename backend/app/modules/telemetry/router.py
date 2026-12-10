from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.telemetry import catalog, service
from app.modules.telemetry.schemas import (
    BackendStatus,
    LogQuery,
    LogResult,
    MetricQuery,
    MetricResult,
    TraceDetail,
    TraceQuery,
    TraceSearchResult,
)

router = APIRouter(prefix="/orgs/{org_id}/telemetry", tags=["telemetry"])


@router.get("/catalog")
async def get_catalog(ctx: TenantContext = require(P.TELEMETRY_READ)) -> list[dict[str, Any]]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "unit": s.unit,
            "description": s.description,
            "group_by": s.group_by,
            "higher_is_worse": s.higher_is_worse,
        }
        for s in catalog.SIGNALS.values()
    ]


@router.post("/metrics/query", response_model=MetricResult)
async def metrics_query(q: MetricQuery, ctx: TenantContext = require(P.TELEMETRY_READ)) -> MetricResult:
    await service.check_services(ctx.db, ctx.org_id, q.services)
    tel = await service.for_org(ctx.db, ctx.org)
    try:
        return await tel.metric_range(q)
    finally:
        await tel.aclose()


@router.post("/logs/query", response_model=LogResult)
async def logs_query(q: LogQuery, ctx: TenantContext = require(P.TELEMETRY_READ)) -> LogResult:
    await service.check_services(ctx.db, ctx.org_id, q.services)
    tel = await service.for_org(ctx.db, ctx.org)
    try:
        return await tel.logs(q)
    finally:
        await tel.aclose()


@router.post("/traces/search", response_model=TraceSearchResult)
async def traces_search(q: TraceQuery, ctx: TenantContext = require(P.TELEMETRY_READ)) -> TraceSearchResult:
    await service.check_services(ctx.db, ctx.org_id, q.services)
    tel = await service.for_org(ctx.db, ctx.org)
    try:
        return await tel.search_traces(q)
    finally:
        await tel.aclose()


@router.get("/traces/{trace_id}", response_model=TraceDetail)
async def trace_detail(trace_id: str, ctx: TenantContext = require(P.TELEMETRY_READ)) -> TraceDetail:
    tel = await service.for_org(ctx.db, ctx.org)
    try:
        return await tel.trace(trace_id)
    finally:
        await tel.aclose()


@router.get("/status", response_model=list[BackendStatus])
async def status(ctx: TenantContext = require(P.TELEMETRY_READ)) -> list[BackendStatus]:
    tel = await service.for_org(ctx.db, ctx.org)
    try:
        return await tel.status()
    finally:
        await tel.aclose()
