"""Organisation administration: API keys, integrations, audit search, quotas, retention, feature flags,
usage and data exports."""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select

from app.core.config import get_settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.db import after_commit, rows_to_dict
from app.core.deps import TenantContext
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    QuotaExceeded,
    UpstreamUnavailable,
    ValidationFailed,
)
from app.core.http import ensure_safe_target
from app.core.pagination import LIKE_ESCAPE, contains_pattern, prefix_pattern
from app.core.rbac import ROLE_RANK, Role
from app.core.security import generate_api_key, generate_token, hash_token
from app.modules.admin.models import ApiKey, DataExport, Integration
from app.modules.admin.schemas import (
    CONFIG_MODELS,
    INBOUND,
    ApiKeyCreate,
    AuditEventOut,
    AuditPage,
    EffectiveSource,
    FlagUpdate,
    IntegrationCreate,
    IntegrationTestResult,
    IntegrationUpdate,
    QuotaUpdate,
    RetentionUpdate,
    UsageOut,
)
from app.modules.ai import service as ai
from app.modules.ai.models import AIRequest
from app.modules.ai.providers import registry
from app.modules.ai.providers.base import ProviderError
from app.modules.alerts.models import AlertRule
from app.modules.audit import service as audit
from app.modules.audit.models import AuditEvent
from app.modules.orgs.models import FeatureFlag, Membership, OrgFeatureFlag, OrgQuota, RetentionPolicy
from app.modules.services.models import Service
from app.modules.telemetry import service as telemetry
from app.modules.telemetry.adapters.loki import LokiAdapter
from app.modules.telemetry.adapters.prometheus import PrometheusAdapter
from app.modules.telemetry.adapters.tempo import TempoAdapter

WEBHOOK_PATHS = {
    "alertmanager_webhook": "alertmanager",
    "alert_webhook": "alerts",
    "deployment_webhook": "deployments",
}


def now() -> datetime:
    return datetime.now(UTC)


# ======================================================================================================
# API keys
# ======================================================================================================
async def list_api_keys(ctx: TenantContext) -> list[ApiKey]:
    return list(
        (
            await ctx.db.execute(
                select(ApiKey).where(ApiKey.org_id == ctx.org_id).order_by(ApiKey.created_at.desc())
            )
        ).scalars()
    )


async def create_api_key(ctx: TenantContext, body: ApiKeyCreate) -> tuple[ApiKey, str]:
    if body.role == Role.OWNER:
        raise ValidationFailed("API keys cannot have the Owner role", code="invalid_role")
    if ROLE_RANK[body.role] > ROLE_RANK[Role(ctx.role)]:
        raise Forbidden("You cannot create a key with more privileges than your own role")
    quota = await ctx.db.get(OrgQuota, ctx.org_id)
    active = (
        await ctx.db.execute(
            select(func.count()).where(ApiKey.org_id == ctx.org_id, ApiKey.revoked_at.is_(None))
        )
    ).scalar_one()
    if quota and active >= quota.max_api_keys:
        raise QuotaExceeded(f"API key limit reached ({quota.max_api_keys})")
    full, prefix, digest = generate_api_key()
    key = ApiKey(
        org_id=ctx.org_id,
        name=body.name,
        prefix=prefix,
        key_hash=digest,
        role=body.role.value,
        created_by=ctx.user_id,
        expires_at=now() + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
    )
    ctx.db.add(key)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "api_key.created",
        ctx=ctx,
        resource_type="api_key",
        resource_id=key.id,
        summary=f"API key '{body.name}' ({body.role.value}) created",
        metadata={"prefix": prefix},
    )
    return key, full


async def revoke_api_key(ctx: TenantContext, key_id: uuid.UUID) -> ApiKey:
    key = await ctx.db.get(ApiKey, key_id)
    if key is None or key.org_id != ctx.org_id:
        raise NotFound("API key not found")
    if key.revoked_at is None:
        key.revoked_at = now()
        await audit.record(
            ctx.db,
            "api_key.revoked",
            ctx=ctx,
            resource_type="api_key",
            resource_id=key.id,
            summary=f"API key '{key.name}' revoked",
        )
    return key


# ======================================================================================================
# Integrations
# ======================================================================================================
def webhook_url(integ: Integration) -> str | None:
    path = WEBHOOK_PATHS.get(integ.kind)
    if path is None:
        return None
    s = get_settings()
    base = (s.public_api_url or s.frontend_url).rstrip("/")
    return f"{base}/api/v1/webhooks/{path}/{integ.id}"


def integration_out(integ: Integration, token: str | None = None) -> dict[str, Any]:
    return {
        "id": integ.id,
        "kind": integ.kind,
        "name": integ.name,
        "enabled": integ.enabled,
        "config": integ.config,
        "has_secret": integ.secret_encrypted is not None,
        "has_webhook_token": integ.webhook_token_hash is not None,
        "webhook_url": webhook_url(integ),
        "status": integ.status,
        "last_check_at": integ.last_check_at,
        "last_error": integ.last_error,
        "last_received_at": integ.last_received_at,
        "created_at": integ.created_at,
        "updated_at": integ.updated_at,
        **({"webhook_token": token} if token is not None else {}),
    }


def _validate_config(kind: str, config: dict[str, Any]) -> dict[str, Any]:
    try:
        return CONFIG_MODELS[kind].model_validate(config).model_dump(mode="json", exclude_none=True)
    except ValidationError as exc:
        raise ValidationFailed(
            f"Invalid {kind} configuration",
            details={"errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
        ) from exc


async def list_integrations(ctx: TenantContext) -> list[Integration]:
    return list(
        (
            await ctx.db.execute(
                select(Integration)
                .where(Integration.org_id == ctx.org_id)
                .order_by(Integration.kind, Integration.name)
            )
        ).scalars()
    )


async def get_integration(ctx: TenantContext, integration_id: uuid.UUID) -> Integration:
    integ = await ctx.db.get(Integration, integration_id)
    if integ is None or integ.org_id != ctx.org_id:
        raise NotFound("Integration not found")
    return integ


async def create_integration(ctx: TenantContext, body: IntegrationCreate) -> tuple[Integration, str | None]:
    config = _validate_config(body.kind, body.config)
    if body.kind == "llm" and config["provider"] == "openai_compatible" and not config.get("base_url"):
        raise ValidationFailed("openai_compatible providers need a base_url")
    if body.kind in ("llm", "sandbox_controller", "prometheus", "loki", "tempo"):
        dup = (
            await ctx.db.execute(
                select(Integration.id).where(
                    Integration.org_id == ctx.org_id,
                    Integration.kind == body.kind,
                    Integration.enabled.is_(True),
                )
            )
        ).first()
        if dup and body.enabled:
            raise Conflict(f"An enabled {body.kind} integration already exists", code="integration_exists")
    exists = (
        await ctx.db.execute(
            select(Integration.id).where(Integration.org_id == ctx.org_id, Integration.name == body.name)
        )
    ).first()
    if exists:
        raise Conflict("An integration with this name already exists", code="integration_name_taken")
    token = generate_token(24) if body.kind in INBOUND else None
    integ = Integration(
        org_id=ctx.org_id,
        kind=body.kind,
        name=body.name,
        enabled=body.enabled,
        config=config,
        secret_encrypted=encrypt_secret(body.secret) if body.secret and body.kind not in INBOUND else None,
        webhook_token_hash=hash_token(token) if token else None,
        status="unknown",
        created_by=ctx.user_id,
    )
    ctx.db.add(integ)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "integration.created",
        ctx=ctx,
        resource_type="integration",
        resource_id=integ.id,
        summary=f"{body.kind} integration '{body.name}' created",
    )
    return integ, token


async def update_integration(
    ctx: TenantContext, integration_id: uuid.UUID, body: IntegrationUpdate
) -> Integration:
    integ = await get_integration(ctx, integration_id)
    changed: list[str] = []
    if body.name is not None and body.name != integ.name:
        integ.name = body.name
        changed.append("name")
    if body.config is not None:
        integ.config = _validate_config(integ.kind, body.config)
        integ.status, integ.last_error = "unknown", None
        changed.append("config")
    if body.secret is not None and integ.kind not in INBOUND:
        integ.secret_encrypted = encrypt_secret(body.secret) if body.secret else None
        integ.status = "unknown"
        changed.append("secret")
    if body.enabled is not None and body.enabled != integ.enabled:
        integ.enabled = body.enabled
        changed.append("enabled")
    integ.updated_at = now()
    await audit.record(
        ctx.db,
        "integration.updated",
        ctx=ctx,
        resource_type="integration",
        resource_id=integ.id,
        summary=f"{integ.kind} integration '{integ.name}' updated: {', '.join(changed) or 'no changes'}",
        metadata={"fields": changed},
    )
    return integ


async def delete_integration(ctx: TenantContext, integration_id: uuid.UUID) -> None:
    integ = await get_integration(ctx, integration_id)
    await audit.record(
        ctx.db,
        "integration.deleted",
        ctx=ctx,
        resource_type="integration",
        resource_id=integ.id,
        summary=f"{integ.kind} integration '{integ.name}' deleted",
    )
    await ctx.db.delete(integ)


async def rotate_webhook_token(ctx: TenantContext, integration_id: uuid.UUID) -> tuple[Integration, str]:
    integ = await get_integration(ctx, integration_id)
    if integ.kind not in INBOUND:
        raise ValidationFailed("Only inbound webhook integrations have tokens")
    token = generate_token(24)
    integ.webhook_token_hash, integ.updated_at = hash_token(token), now()
    await audit.record(
        ctx.db,
        "integration.token_rotated",
        ctx=ctx,
        resource_type="integration",
        resource_id=integ.id,
        summary=f"Webhook token rotated for '{integ.name}'",
    )
    return integ, token


async def test_integration(
    ctx: TenantContext, integration_id: uuid.UUID, *, transport: httpx.AsyncBaseTransport | None = None
) -> IntegrationTestResult:
    """Perform a real call against the integration and record the outcome."""
    integ = await get_integration(ctx, integration_id)
    t0 = time.perf_counter()
    ok, detail, latency = False, "", None
    try:
        if integ.kind in ("prometheus", "loki", "tempo"):
            adapter_cls = {"prometheus": PrometheusAdapter, "loki": LokiAdapter, "tempo": TempoAdapter}[
                integ.kind
            ]
            cfg = telemetry._backend_from_integration(integ.kind, integ)
            if cfg.source != "integration":
                raise ValidationFailed("Integration is disabled or has no base_url")
            adapter = adapter_cls(cfg)
            try:
                latency = await adapter.ready()  # type: ignore[attr-defined]
            finally:
                await adapter.aclose()
            ok, detail = True, f"{integ.kind} is ready"
        elif integ.kind in ("sandbox_controller", "grafana"):
            path = "/health" if integ.kind == "sandbox_controller" else "/api/health"
            await ensure_safe_target(str(integ.config["base_url"]))
            async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
                r = await http.get(str(integ.config["base_url"]).rstrip("/") + path)
            ok, detail = r.status_code < 400, f"HTTP {r.status_code}"
        elif integ.kind == "llm":
            ok, detail = await _test_llm(ctx, integ)
        else:  # inbound webhooks: nothing to call; report whether events arrive
            ok = integ.webhook_token_hash is not None and integ.enabled
            detail = (
                f"Last event received {integ.last_received_at.isoformat()}"
                if integ.last_received_at
                else "Webhook is configured; no event received yet"
            )
            if not ok:
                detail = "Webhook is disabled or has no token"
    except UpstreamUnavailable as exc:
        detail = exc.message
    except (httpx.HTTPError, OSError) as exc:
        detail = f"{type(exc).__name__}: {str(exc)[:200]}"
    latency = latency if latency is not None else (time.perf_counter() - t0) * 1000
    integ.status, integ.last_check_at = ("ok" if ok else "error"), now()
    integ.last_error = None if ok else detail[:2000]
    await audit.record(
        ctx.db,
        "integration.tested",
        ctx=ctx,
        resource_type="integration",
        resource_id=integ.id,
        summary=f"Test of '{integ.name}': {'ok' if ok else 'failed'}",
    )
    return IntegrationTestResult(ok=ok, status=integ.status, latency_ms=round(latency, 1), detail=detail)


async def _test_llm(ctx: TenantContext, integ: Integration) -> tuple[bool, str]:
    c = integ.config
    cfg = registry.LLMConfig(
        provider=str(c["provider"]),
        model=str(c["model"]),
        api_key=decrypt_secret(integ.secret_encrypted),
        base_url=c.get("base_url"),
        timeout_seconds=float(c.get("timeout_seconds", 30)),
        max_retries=0,
        max_output_tokens=16,
        price_per_1k_input_usd=float(c.get("price_per_1k_input", 0)),
        price_per_1k_output_usd=float(c.get("price_per_1k_output", 0)),
        source="integration",
    )
    req = AIRequest(
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        purpose="integration_test",
        provider=cfg.provider,
        model=cfg.model,
        status="running",
        created_at=now(),
    )
    ctx.db.add(req)
    provider = registry.build(cfg)
    t0 = time.perf_counter()
    try:
        res = await provider.complete("Reply with the single word OK.", "Connectivity check.", max_tokens=16)
        req.status, req.attempts = "succeeded", res.attempts
        req.input_tokens, req.output_tokens = res.input_tokens, res.output_tokens
        req.cost_usd = ai._cost(cfg, res.input_tokens, res.output_tokens)
        return True, f"{cfg.provider}/{cfg.model} answered ({res.input_tokens}+{res.output_tokens} tokens)"
    except ProviderError as exc:
        req.status, req.error = "provider_error", str(exc)[:2000]
        return False, str(exc)[:500]
    finally:
        req.latency_ms = int((time.perf_counter() - t0) * 1000)
        await provider.aclose()


async def effective_sources(ctx: TenantContext) -> list[EffectiveSource]:
    """Where telemetry/LLM/sandbox actually come from for this org (integration, platform default or none)."""
    rows = {i.kind: i for i in await list_integrations(ctx) if i.enabled}
    out = []
    for kind in ("prometheus", "loki", "tempo"):
        cfg = telemetry._backend_from_integration(kind, rows.get(kind))
        out.append(EffectiveSource(kind=kind, source=cfg.source, detail=cfg.base_url or "not configured"))
    llm = await registry.resolve_config(ctx.db, ctx.org_id)
    out.append(
        EffectiveSource(
            kind="llm",
            source=llm.source if llm.enabled else "not_configured",  # type: ignore[arg-type]
            detail=f"{llm.provider}/{llm.model}" if llm.enabled else "AI features disabled",
        )
    )
    from app.modules.actions.service import sandbox_target

    sb = await sandbox_target(ctx.db, ctx.org_id)
    out.append(
        EffectiveSource(
            kind="sandbox_controller",
            source=("integration" if "sandbox_controller" in rows else "platform_default")
            if sb
            else "not_configured",
            detail=sb[0] if sb else "remediations are simulated only",
        )
    )
    return out


# ======================================================================================================
# Audit
# ======================================================================================================
def _cursor(ev: AuditEvent) -> str:
    return base64.urlsafe_b64encode(f"{ev.created_at.isoformat()}|{ev.id}".encode()).decode()


async def search_audit(
    ctx: TenantContext,
    *,
    actor: str | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> AuditPage:
    stmt = select(AuditEvent).where(AuditEvent.org_id == ctx.org_id)
    if actor:
        stmt = stmt.where(
            or_(
                AuditEvent.actor_label.ilike(contains_pattern(actor), escape=LIKE_ESCAPE),
                AuditEvent.actor_type == actor,
            )
        )
    if action:
        stmt = stmt.where(AuditEvent.action.like(prefix_pattern(action), escape=LIKE_ESCAPE))
    if resource_type:
        stmt = stmt.where(AuditEvent.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditEvent.resource_id == resource_id)
    if since:
        stmt = stmt.where(AuditEvent.created_at >= since)
    if until:
        stmt = stmt.where(AuditEvent.created_at < until)
    if q:
        stmt = stmt.where(AuditEvent.summary.ilike(contains_pattern(q), escape=LIKE_ESCAPE))
    if cursor:
        try:
            ts, cid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
            c_at, c_id = datetime.fromisoformat(ts), uuid.UUID(cid)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValidationFailed("Invalid cursor") from exc
        stmt = stmt.where(
            or_(AuditEvent.created_at < c_at, and_(AuditEvent.created_at == c_at, AuditEvent.id < c_id))
        )
    rows = list(
        (
            await ctx.db.execute(
                stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(
        items=[AuditEventOut.model_validate(r) for r in rows],
        next_cursor=_cursor(rows[-1]) if more and rows else None,
    )


# ======================================================================================================
# Quotas, retention, flags
# ======================================================================================================
async def get_quota(ctx: TenantContext) -> OrgQuota:
    q = await ctx.db.get(OrgQuota, ctx.org_id)
    if q is None:
        q = OrgQuota(org_id=ctx.org_id, updated_at=now())
        ctx.db.add(q)
        await ctx.db.flush()
    return q


async def update_quota(ctx: TenantContext, body: QuotaUpdate) -> OrgQuota:
    if ctx.role != Role.OWNER.value:
        raise Forbidden("Only the organisation Owner can change plan limits")
    q = await get_quota(ctx)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(q, k, v)
    q.updated_at = now()
    await audit.record(
        ctx.db,
        "org.quotas_updated",
        ctx=ctx,
        resource_type="org_quota",
        resource_id=ctx.org_id,
        metadata=changes,
    )
    return q


async def get_retention(ctx: TenantContext) -> RetentionPolicy:
    r = await ctx.db.get(RetentionPolicy, ctx.org_id)
    if r is None:
        r = RetentionPolicy(org_id=ctx.org_id, updated_at=now())
        ctx.db.add(r)
        await ctx.db.flush()
    return r


async def update_retention(ctx: TenantContext, body: RetentionUpdate) -> RetentionPolicy:
    r = await get_retention(ctx)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(r, k, v)
    r.updated_at = now()
    await audit.record(
        ctx.db,
        "org.retention_updated",
        ctx=ctx,
        resource_type="retention_policy",
        resource_id=ctx.org_id,
        metadata=changes,
    )
    return r


async def update_flags(ctx: TenantContext, body: FlagUpdate) -> None:
    known = set((await ctx.db.execute(select(FeatureFlag.key))).scalars())
    unknown = set(body.flags) - known
    if unknown:
        raise ValidationFailed(f"Unknown feature flag(s): {', '.join(sorted(unknown))}")
    for key, enabled in body.flags.items():
        row = await ctx.db.get(OrgFeatureFlag, (ctx.org_id, key))
        if enabled is None:
            if row is not None:
                await ctx.db.delete(row)
            continue
        if row is None:
            ctx.db.add(
                OrgFeatureFlag(
                    org_id=ctx.org_id, key=key, enabled=enabled, updated_by=ctx.user_id, updated_at=now()
                )
            )
        else:
            row.enabled, row.updated_by, row.updated_at = enabled, ctx.user_id, now()
    await audit.record(
        ctx.db,
        "org.feature_flags_updated",
        ctx=ctx,
        resource_type="feature_flags",
        resource_id=ctx.org_id,
        metadata={k: v for k, v in body.flags.items()},
    )


# ======================================================================================================
# Usage
# ======================================================================================================
async def usage(ctx: TenantContext) -> UsageOut:
    db, org_id = ctx.db, ctx.org_id
    start = ai.month_start()
    tokens, cost = await ai.usage(db, org_id)
    quota = await get_quota(ctx)
    base = select(AIRequest).where(AIRequest.org_id == org_id, AIRequest.created_at >= start).subquery()
    by_status = rows_to_dict(
        (await db.execute(select(base.c.status, func.count()).group_by(base.c.status))).all()
    )
    by_purpose = rows_to_dict(
        (await db.execute(select(base.c.purpose, func.count()).group_by(base.c.purpose))).all()
    )
    day = func.date_trunc("day", base.c.created_at)
    daily = [
        {
            "day": d.date().isoformat(),
            "requests": n,
            "tokens": int(t or 0),
            "cost_usd": round(float(c or 0), 6),
        }
        for d, n, t, c in (
            await db.execute(
                select(
                    day,
                    func.count(),
                    func.sum(base.c.input_tokens + base.c.output_tokens),
                    func.sum(base.c.cost_usd),
                )
                .group_by(day)
                .order_by(day)
            )
        ).all()
    ]

    async def count(model: Any, *where: Any) -> int:
        return int((await db.execute(select(func.count()).select_from(model).where(*where))).scalar_one())

    counts = {
        "services": await count(Service, Service.org_id == org_id),
        "members": await count(Membership, Membership.org_id == org_id),
        "alert_rules": await count(AlertRule, AlertRule.org_id == org_id),
        "api_keys": await count(ApiKey, ApiKey.org_id == org_id, ApiKey.revoked_at.is_(None)),
    }
    return UsageOut(
        period_start=start,
        ai_tokens=tokens,
        ai_cost_usd=round(cost, 6),
        ai_token_budget=quota.ai_monthly_token_budget,
        ai_cost_budget_usd=quota.ai_monthly_cost_budget_usd,
        ai_requests_by_status=by_status,
        ai_requests_by_purpose=by_purpose,
        ai_daily=daily,
        counts=counts,
        limits={
            "services": quota.max_services,
            "members": quota.max_members,
            "alert_rules": quota.max_alert_rules,
            "api_keys": quota.max_api_keys,
        },
    )


# ======================================================================================================
# Exports
# ======================================================================================================
async def list_exports(ctx: TenantContext) -> list[DataExport]:
    return list(
        (
            await ctx.db.execute(
                select(DataExport)
                .where(DataExport.org_id == ctx.org_id)
                .order_by(DataExport.created_at.desc())
                .limit(50)
            )
        ).scalars()
    )


async def request_export(ctx: TenantContext) -> DataExport:
    running = (
        await ctx.db.execute(
            select(DataExport.id).where(
                DataExport.org_id == ctx.org_id, DataExport.status.in_(("pending", "running"))
            )
        )
    ).first()
    if running:
        raise Conflict("An export is already being prepared", code="export_in_progress")
    exp = DataExport(org_id=ctx.org_id, requested_by=ctx.user_id, status="pending")
    ctx.db.add(exp)
    await ctx.db.flush()
    await audit.record(
        ctx.db, "org.export_requested", ctx=ctx, resource_type="data_export", resource_id=exp.id
    )
    org_id, export_id = str(ctx.org_id), str(exp.id)

    def _send() -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("sentinel.maintenance.build_export", args=[org_id, export_id])

    after_commit(ctx.db, _send)
    return exp


async def export_file(ctx: TenantContext, export_id: uuid.UUID) -> Path:
    exp = await ctx.db.get(DataExport, export_id)
    if exp is None or exp.org_id != ctx.org_id:
        raise NotFound("Export not found")
    if exp.status != "completed" or not exp.file_path:
        raise Conflict("Export is not ready", code="export_not_ready")
    if exp.expires_at and exp.expires_at < now():
        raise Conflict("Export has expired; request a new one", code="export_expired")
    path = Path(exp.file_path)
    root = Path(get_settings().export_dir).resolve()
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise NotFound("Export file is no longer available")
    await audit.record(
        ctx.db, "org.export_downloaded", ctx=ctx, resource_type="data_export", resource_id=exp.id
    )
    return path


def dumps(v: Any) -> str:
    return json.dumps(v, default=str, separators=(",", ":"))
