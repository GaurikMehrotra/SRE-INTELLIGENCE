from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.evaluation import metrics, service
from app.modules.evaluation.schemas import (
    Comparison,
    DatasetOut,
    MetricDefinition,
    ResultOut,
    RunCreate,
    RunDetail,
    RunOut,
)

router = APIRouter(prefix="/orgs/{org_id}/evaluation", tags=["evaluation"])


@router.get("/datasets", response_model=list[DatasetOut])
async def datasets(ctx: TenantContext = require(P.EVALUATION_READ)) -> list[DatasetOut]:
    return service.list_datasets()


@router.get("/metrics", response_model=list[MetricDefinition])
async def metric_definitions(ctx: TenantContext = require(P.EVALUATION_READ)) -> list[MetricDefinition]:
    return [
        MetricDefinition(key=k, label=metrics.LABELS[k], aggregation=agg, higher_is_better=hib)
        for k, (agg, hib) in metrics.METRICS.items()
    ]


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    limit: int = Query(50, ge=1, le=200), ctx: TenantContext = require(P.EVALUATION_READ)
) -> list[RunOut]:
    return [RunOut.model_validate(r) for r in await service.list_runs(ctx, limit)]


@router.post("/runs", response_model=RunOut, status_code=202)
async def create_run(body: RunCreate, ctx: TenantContext = require(P.EVALUATION_RUN)) -> RunOut:
    run = await service.create_run(ctx, body)
    await ctx.db.commit()
    return RunOut.model_validate(run)


@router.get("/runs/compare", response_model=Comparison)
async def compare(
    base: uuid.UUID, target: uuid.UUID, ctx: TenantContext = require(P.EVALUATION_READ)
) -> Comparison:
    return await service.compare(ctx, base, target)


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, ctx: TenantContext = require(P.EVALUATION_READ)) -> RunDetail:
    run, rows = await service.get_run(ctx, run_id)
    return RunDetail(
        **RunOut.model_validate(run).model_dump(), results=[ResultOut.model_validate(r) for r in rows]
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: uuid.UUID, ctx: TenantContext = require(P.EVALUATION_RUN)) -> RunOut:
    run = await service.cancel_run(ctx, run_id)
    await ctx.db.commit()
    return RunOut.model_validate(run)
