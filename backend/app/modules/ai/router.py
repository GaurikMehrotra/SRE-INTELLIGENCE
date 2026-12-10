from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.ai import service
from app.modules.ai.schemas import AIStatus, AnalysisOut, AnalysisRequest, FeedbackIn

router = APIRouter(prefix="/orgs/{org_id}", tags=["ai"])


@router.get("/ai/status", response_model=AIStatus)
async def ai_status(ctx: TenantContext = require(P.INCIDENTS_READ)) -> AIStatus:
    return await service.status(ctx.db, ctx.org_id)


@router.post("/incidents/{incident_id}/ai/analyses", response_model=AnalysisOut, status_code=202)
async def create_analysis(
    incident_id: uuid.UUID, body: AnalysisRequest, ctx: TenantContext = require(P.AI_INVOKE)
) -> AnalysisOut:
    a = await service.request_analysis(ctx, incident_id, body.purpose, body.question)
    await ctx.db.commit()
    return (await service.to_out(ctx.db, [a]))[0]


@router.get("/incidents/{incident_id}/ai/analyses", response_model=list[AnalysisOut])
async def list_analyses(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> list[AnalysisOut]:
    return await service.to_out(ctx.db, await service.list_analyses(ctx, incident_id))


@router.get("/incidents/{incident_id}/ai/analyses/{analysis_id}", response_model=AnalysisOut)
async def get_analysis(
    incident_id: uuid.UUID, analysis_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> AnalysisOut:
    return (await service.to_out(ctx.db, [await service.get_analysis(ctx, incident_id, analysis_id)]))[0]


@router.post("/incidents/{incident_id}/ai/analyses/{analysis_id}/feedback", response_model=AnalysisOut)
async def feedback(
    incident_id: uuid.UUID,
    analysis_id: uuid.UUID,
    body: FeedbackIn,
    ctx: TenantContext = require(P.INCIDENTS_WRITE),
) -> AnalysisOut:
    a = await service.feedback(ctx, incident_id, analysis_id, body.rating, body.comment)
    await ctx.db.commit()
    return (await service.to_out(ctx.db, [a]))[0]
