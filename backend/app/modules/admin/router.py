"""Administration API: API keys, integrations, audit log, quotas, retention, feature flags, usage, exports,
overview."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.admin import overview as overview_mod
from app.modules.admin import service
from app.modules.admin.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    AuditPage,
    EffectiveSource,
    ExportOut,
    FlagOut,
    FlagUpdate,
    IntegrationCreate,
    IntegrationCreated,
    IntegrationOut,
    IntegrationTestResult,
    IntegrationUpdate,
    OverviewOut,
    QuotaOut,
    QuotaUpdate,
    RetentionOut,
    RetentionUpdate,
    UsageOut,
)
from app.modules.orgs import flags

router = APIRouter(prefix="/orgs/{org_id}", tags=["administration"])


# ---- overview ----------------------------------------------------------------------------------------
@router.get("/overview", response_model=OverviewOut)
async def overview(ctx: TenantContext = require(P.ORG_READ)) -> OverviewOut:
    return await overview_mod.overview(ctx)


# ---- API keys ----------------------------------------------------------------------------------------
@router.get("/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(ctx: TenantContext = require(P.API_KEYS_MANAGE)) -> list[ApiKeyOut]:
    return [ApiKeyOut.model_validate(k) for k in await service.list_api_keys(ctx)]


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    body: ApiKeyCreate, ctx: TenantContext = require(P.API_KEYS_MANAGE)
) -> ApiKeyCreated:
    key, full = await service.create_api_key(ctx, body)
    await ctx.db.commit()
    return ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=full)


@router.delete("/api-keys/{key_id}", response_model=ApiKeyOut)
async def revoke_api_key(key_id: uuid.UUID, ctx: TenantContext = require(P.API_KEYS_MANAGE)) -> ApiKeyOut:
    key = await service.revoke_api_key(ctx, key_id)
    await ctx.db.commit()
    return ApiKeyOut.model_validate(key)


# ---- integrations ------------------------------------------------------------------------------------
@router.get("/integrations", response_model=list[IntegrationOut])
async def list_integrations(ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)) -> list[IntegrationOut]:
    return [IntegrationOut(**service.integration_out(i)) for i in await service.list_integrations(ctx)]


@router.get("/integrations/effective", response_model=list[EffectiveSource])
async def effective_sources(ctx: TenantContext = require(P.ORG_READ)) -> list[EffectiveSource]:
    return await service.effective_sources(ctx)


@router.post("/integrations", response_model=IntegrationCreated, status_code=201)
async def create_integration(
    body: IntegrationCreate, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> IntegrationCreated:
    integ, token = await service.create_integration(ctx, body)
    await ctx.db.commit()
    await ctx.db.refresh(integ)
    return IntegrationCreated(**service.integration_out(integ, token))


@router.get("/integrations/{integration_id}", response_model=IntegrationOut)
async def get_integration(
    integration_id: uuid.UUID, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> IntegrationOut:
    return IntegrationOut(**service.integration_out(await service.get_integration(ctx, integration_id)))


@router.patch("/integrations/{integration_id}", response_model=IntegrationOut)
async def update_integration(
    integration_id: uuid.UUID, body: IntegrationUpdate, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> IntegrationOut:
    integ = await service.update_integration(ctx, integration_id, body)
    await ctx.db.commit()
    await ctx.db.refresh(integ)
    return IntegrationOut(**service.integration_out(integ))


@router.delete("/integrations/{integration_id}", status_code=204, response_model=None)
async def delete_integration(
    integration_id: uuid.UUID, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> None:
    await service.delete_integration(ctx, integration_id)
    await ctx.db.commit()


@router.post("/integrations/{integration_id}/test", response_model=IntegrationTestResult)
async def test_integration(
    integration_id: uuid.UUID, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> IntegrationTestResult:
    result = await service.test_integration(ctx, integration_id)
    await ctx.db.commit()
    return result


@router.post("/integrations/{integration_id}/rotate-webhook-token", response_model=IntegrationCreated)
async def rotate_webhook_token(
    integration_id: uuid.UUID, ctx: TenantContext = require(P.INTEGRATIONS_MANAGE)
) -> IntegrationCreated:
    integ, token = await service.rotate_webhook_token(ctx, integration_id)
    await ctx.db.commit()
    await ctx.db.refresh(integ)
    return IntegrationCreated(**service.integration_out(integ, token))


# ---- audit -------------------------------------------------------------------------------------------
@router.get("/audit-events", response_model=AuditPage)
async def audit_events(
    actor: str | None = Query(None, max_length=200),
    action: str | None = Query(None, max_length=100),
    resource_type: str | None = Query(None, max_length=64),
    resource_id: str | None = Query(None, max_length=64),
    since: datetime | None = None,
    until: datetime | None = None,
    q: str | None = Query(None, max_length=200),
    cursor: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    ctx: TenantContext = require(P.AUDIT_READ),
) -> AuditPage:
    return await service.search_audit(
        ctx,
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        since=since,
        until=until,
        q=q,
        cursor=cursor,
        limit=limit,
    )


# ---- quotas / retention / flags / usage --------------------------------------------------------------
@router.get("/quotas", response_model=QuotaOut)
async def get_quotas(ctx: TenantContext = require(P.ORG_READ)) -> QuotaOut:
    return QuotaOut.model_validate(await service.get_quota(ctx))


@router.put("/quotas", response_model=QuotaOut)
async def update_quotas(body: QuotaUpdate, ctx: TenantContext = require(P.ORG_UPDATE)) -> QuotaOut:
    q = await service.update_quota(ctx, body)
    await ctx.db.commit()
    return QuotaOut.model_validate(q)


@router.get("/retention", response_model=RetentionOut)
async def get_retention(ctx: TenantContext = require(P.ORG_READ)) -> RetentionOut:
    return RetentionOut.model_validate(await service.get_retention(ctx))


@router.put("/retention", response_model=RetentionOut)
async def update_retention(body: RetentionUpdate, ctx: TenantContext = require(P.ORG_UPDATE)) -> RetentionOut:
    r = await service.update_retention(ctx, body)
    await ctx.db.commit()
    return RetentionOut.model_validate(r)


@router.get("/feature-flags", response_model=list[FlagOut])
async def get_flags(ctx: TenantContext = require(P.ORG_READ)) -> list[FlagOut]:
    return [FlagOut(**f) for f in await flags.all_flags(ctx.db, ctx.org_id)]  # type: ignore[arg-type]


@router.put("/feature-flags", response_model=list[FlagOut])
async def update_flags(body: FlagUpdate, ctx: TenantContext = require(P.ORG_UPDATE)) -> list[FlagOut]:
    await service.update_flags(ctx, body)
    await ctx.db.commit()
    return [FlagOut(**f) for f in await flags.all_flags(ctx.db, ctx.org_id)]  # type: ignore[arg-type]


@router.get("/usage", response_model=UsageOut)
async def usage(ctx: TenantContext = require(P.USAGE_READ)) -> UsageOut:
    return await service.usage(ctx)


# ---- exports -----------------------------------------------------------------------------------------
@router.get("/exports", response_model=list[ExportOut])
async def list_exports(ctx: TenantContext = require(P.DATA_EXPORT)) -> list[ExportOut]:
    return [ExportOut.model_validate(e) for e in await service.list_exports(ctx)]


@router.post("/exports", response_model=ExportOut, status_code=202)
async def request_export(ctx: TenantContext = require(P.DATA_EXPORT)) -> ExportOut:
    exp = await service.request_export(ctx)
    await ctx.db.commit()
    await ctx.db.refresh(exp)
    return ExportOut.model_validate(exp)


@router.get("/exports/{export_id}/download", response_class=FileResponse)
async def download_export(export_id: uuid.UUID, ctx: TenantContext = require(P.DATA_EXPORT)) -> FileResponse:
    path = await service.export_file(ctx, export_id)
    await ctx.db.commit()
    return FileResponse(path, media_type="application/zip", filename=path.name)
