"""AI analyses: permission/flag/budget gate → evidence pack → provider → parse/repair → validation → storage.

Requests are queued (``ai`` Celery queue) and executed by the worker; the API returns the pending analysis.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import get_settings
from app.core.db import after_commit, rows_to_dict
from app.core.deps import TenantContext
from app.core.errors import NotFound, QuotaExceeded
from app.core.logging import get_logger
from app.core.metrics import AI_REQUESTS, AI_TOKENS
from app.modules.ai import pack as packs
from app.modules.ai import prompts, validation
from app.modules.ai.models import AIAnalysis, AIRequest
from app.modules.ai.providers import registry
from app.modules.ai.providers.base import LLMConfig, ProviderError
from app.modules.ai.schemas import AIStatus, AnalysisOut
from app.modules.audit import service as audit
from app.modules.incidents import service as incidents
from app.modules.incidents.models import Incident
from app.modules.orgs import flags
from app.modules.orgs.models import Organization, OrgQuota

log = get_logger(__name__)


def now() -> datetime:
    return datetime.now(UTC)


def month_start(t: datetime | None = None) -> datetime:
    t = t or now()
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def usage(db: AsyncSession, org_id: uuid.UUID) -> tuple[int, float]:
    row = (
        await db.execute(
            select(
                func.coalesce(func.sum(AIRequest.input_tokens + AIRequest.output_tokens), 0),
                func.coalesce(func.sum(AIRequest.cost_usd), 0.0),
            ).where(AIRequest.org_id == org_id, AIRequest.created_at >= month_start())
        )
    ).one()
    return int(row[0]), float(row[1])


async def status(db: AsyncSession, org_id: uuid.UUID) -> AIStatus:
    cfg = await registry.resolve_config(db, org_id)
    quota = await db.get(OrgQuota, org_id)
    tokens, cost = await usage(db, org_id)
    return AIStatus(
        enabled=cfg.enabled and await flags.is_enabled(db, org_id, "ai_assistant"),
        provider=cfg.provider,
        model=cfg.model,
        source=cfg.source,
        month_tokens_used=tokens,
        month_tokens_budget=quota.ai_monthly_token_budget if quota else 0,
        month_cost_usd=round(cost, 4),
        month_cost_budget_usd=quota.ai_monthly_cost_budget_usd if quota else 0.0,
    )


def _cost(cfg: LLMConfig, tin: int, tout: int) -> float:
    return round(tin / 1000 * cfg.price_per_1k_input_usd + tout / 1000 * cfg.price_per_1k_output_usd, 6)


async def check_budget(
    db: AsyncSession, org_id: uuid.UUID, cfg: LLMConfig, est_in: int, max_out: int
) -> None:
    quota = await db.get(OrgQuota, org_id)
    if quota is None:
        return
    tokens, cost = await usage(db, org_id)
    if tokens + est_in + max_out > quota.ai_monthly_token_budget:
        raise QuotaExceeded(
            "Monthly AI token budget would be exceeded",
            code="ai_budget_exceeded",
            details={"used": tokens, "budget": quota.ai_monthly_token_budget},
        )
    if cost + _cost(cfg, est_in, max_out) > quota.ai_monthly_cost_budget_usd:
        raise QuotaExceeded(
            "Monthly AI cost budget would be exceeded",
            code="ai_budget_exceeded",
            details={"used_usd": round(cost, 4), "budget_usd": quota.ai_monthly_cost_budget_usd},
        )


async def to_out(db: AsyncSession, items: list[AIAnalysis]) -> list[AnalysisOut]:
    req_ids = [a.ai_request_id for a in items if a.ai_request_id]
    issues: dict[uuid.UUID, list[dict[str, Any]]] = {}
    if req_ids:
        issues = rows_to_dict(
            (
                await db.execute(
                    select(AIRequest.id, AIRequest.validation_issues).where(AIRequest.id.in_(req_ids))
                )
            ).all()
        )
    out = []
    for a in items:
        o = AnalysisOut.model_validate(a)
        o.validation_issues = issues.get(a.ai_request_id, []) if a.ai_request_id else []
        out.append(o)
    return out


async def request_analysis(
    ctx: TenantContext, incident_id: uuid.UUID, purpose: str, question: str, *, enqueue: bool = True
) -> AIAnalysis:
    """API entry: gate checks happen synchronously so refusals are immediate and recorded."""
    inc = await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    await flags.require(ctx.db, ctx.org_id, "ai_assistant")
    if ctx.user_id:
        s = get_settings()
        await ratelimit.enforce(f"ai:{ctx.user_id}", s.rate_limit_ai_per_user, 60, "AI requests")
    cfg = await registry.resolve_config(ctx.db, ctx.org_id)
    t = now()
    analysis = AIAnalysis(
        org_id=ctx.org_id,
        incident_id=inc.id,
        purpose=purpose,
        question=question,
        status="pending",
        output={},
        evidence_refs=[],
        created_by=ctx.user_id,
        created_at=t,
        provider=cfg.provider,
        model=cfg.model,
    )
    ctx.db.add(analysis)
    if not cfg.enabled:
        req = AIRequest(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            incident_id=inc.id,
            purpose=purpose,
            provider=cfg.provider,
            model=cfg.model,
            status="disabled",
            created_at=t,
        )
        ctx.db.add(req)
        await ctx.db.flush()
        analysis.ai_request_id, analysis.status, analysis.completed_at = req.id, "disabled", t
        analysis.error = (
            "No LLM provider is configured. Deterministic correlation, candidate causes and "
            "postmortem drafts remain available."
        )
        AI_REQUESTS.labels(cfg.provider, "disabled").inc()
        return analysis
    quota = await ctx.db.get(OrgQuota, ctx.org_id)
    max_out = min(cfg.max_output_tokens, quota.ai_max_output_tokens if quota else cfg.max_output_tokens)
    try:
        await check_budget(ctx.db, ctx.org_id, cfg, get_settings().llm_max_input_chars // 4, max_out)
    except QuotaExceeded as exc:
        req = AIRequest(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            incident_id=inc.id,
            purpose=purpose,
            provider=cfg.provider,
            model=cfg.model,
            status="budget_exceeded",
            error=exc.message,
            created_at=t,
        )
        ctx.db.add(req)
        await ctx.db.flush()
        analysis.ai_request_id, analysis.status, analysis.error, analysis.completed_at = (
            req.id,
            "refused",
            exc.message,
            t,
        )
        AI_REQUESTS.labels(cfg.provider, "budget_exceeded").inc()
        return analysis
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "ai.analysis_requested",
        ctx=ctx,
        resource_type="incident",
        resource_id=inc.id,
        summary=f"{purpose} analysis requested",
        metadata={"analysis_id": str(analysis.id)},
    )
    if enqueue:
        aid, oid = str(analysis.id), str(ctx.org_id)

        def _send() -> None:
            from app.workers.celery_app import celery_app

            celery_app.send_task("sentinel.ai.run_analysis", args=[oid, aid])

        after_commit(ctx.db, _send)
    return analysis


@dataclass
class ModelRun:
    parsed: Any
    attempts: int
    input_tokens: int
    output_tokens: int
    issues: list[dict[str, Any]]


async def run_model(provider: Any, system: str, user: str, purpose: str, max_out: int) -> ModelRun:
    """One completion plus at most one schema-repair attempt. Raises ParseFailure / ProviderError."""
    result = await provider.complete(system, user, max_tokens=max_out)
    attempts, tin, tout = result.attempts, result.input_tokens, result.output_tokens
    issues: list[dict[str, Any]] = []
    try:
        parsed = validation.parse(purpose, result.text)
    except validation.ParseFailure as first:
        issues.append({"code": "schema_repair", "detail": str(first)[:500], "path": None})
        repair = await provider.complete(
            system, user + "\n\n" + prompts.repair_prompt(result.text, str(first)), max_tokens=max_out
        )
        attempts += repair.attempts
        tin, tout = tin + repair.input_tokens, tout + repair.output_tokens
        parsed = validation.parse(purpose, repair.text)
    return ModelRun(parsed, attempts, tin, tout, issues)


async def execute(db: AsyncSession, org: Organization, analysis_id: uuid.UUID) -> AIAnalysis:
    """Worker entry: build pack, call the model (≤1 repair), validate, persist."""
    a = await db.get(AIAnalysis, analysis_id)
    if a is None:
        raise NotFound("Analysis not found")
    if a.status != "pending":
        return a
    inc = await db.get(Incident, a.incident_id)
    assert inc is not None
    s = get_settings()
    cfg = await registry.resolve_config(db, org.id)
    quota = await db.get(OrgQuota, org.id)
    max_out = min(cfg.max_output_tokens, quota.ai_max_output_tokens if quota else cfg.max_output_tokens)
    pack = await packs.build(db, inc)
    system = prompts.system_prompt()
    user, dropped = prompts.user_prompt(pack, a.purpose, a.question, max_chars=s.llm_max_input_chars)
    req = AIRequest(
        org_id=org.id,
        user_id=a.created_by,
        incident_id=inc.id,
        purpose=a.purpose,
        provider=cfg.provider,
        model=cfg.model,
        status="running",
        created_at=now(),
        prompt_chars=len(system) + len(user),
        prompt_hash=hashlib.sha256((system + user).encode()).hexdigest(),
    )
    db.add(req)
    await db.flush()
    a.ai_request_id, a.correlation_run_id, a.provider, a.model = req.id, pack.run_id, cfg.provider, cfg.model
    issues: list[dict[str, Any]] = (
        [
            {
                "code": "evidence_truncated",
                "detail": f"{len(dropped)} evidence item(s) omitted to fit the input budget",
                "path": None,
            }
        ]
        if dropped
        else []
    )
    t0 = time.perf_counter()
    provider = None
    try:
        if not cfg.enabled:
            raise ProviderError("No LLM provider is configured")
        await check_budget(db, org.id, cfg, req.prompt_chars // 4, max_out)
        provider = registry.build(cfg)
        mr = await run_model(provider, system, user, a.purpose, max_out)
        req.attempts, tin, tout, parsed = mr.attempts, mr.input_tokens, mr.output_tokens, mr.parsed
        issues += mr.issues
        output, v_issues = validation.validate(a.purpose, parsed, pack)
        issues += v_issues
        req.input_tokens, req.output_tokens, req.cost_usd = tin, tout, _cost(cfg, tin, tout)
        a.output, a.abstained = output, bool(output.get("abstained"))
        a.evidence_refs = sorted(_cited(output), key=lambda r: int(r[1:]) if r[1:].isdigit() else 0)
        a.status = "abstained" if a.abstained else "completed"
        req.status = "succeeded"
        AI_TOKENS.labels(cfg.provider, "input").inc(tin)
        AI_TOKENS.labels(cfg.provider, "output").inc(tout)
    except validation.ParseFailure as exc:
        a.status, a.error, req.status = (
            "failed",
            "The model response did not match the required schema",
            "invalid_output",
        )
        issues.append({"code": "schema_invalid", "detail": str(exc)[:500], "path": None})
    except ProviderError as exc:
        a.status, a.error, req.status = "failed", str(exc)[:1000], "provider_error"
        req.error = str(exc)[:2000]
    except QuotaExceeded as exc:
        a.status, a.error, req.status = "refused", exc.message, "budget_exceeded"
    except Exception as exc:  # record any other failure on the request row
        log.exception("ai_analysis_failed", analysis_id=str(a.id))
        a.status, a.error, req.status = "failed", type(exc).__name__, "error"
        req.error = str(exc)[:2000]
    finally:
        if provider is not None:
            await provider.aclose()
    req.latency_ms = int((time.perf_counter() - t0) * 1000)
    req.validation_issues = issues
    a.completed_at = now()
    AI_REQUESTS.labels(cfg.provider, req.status).inc()
    if a.purpose == "postmortem":
        from app.modules.postmortems.service import apply_ai_draft

        await apply_ai_draft(db, a)
    label = {"completed": "completed", "abstained": "abstained (insufficient evidence)"}.get(
        a.status, a.status
    )
    await incidents.add_event(
        db,
        inc,
        "ai_analysis",
        f"AI {a.purpose} analysis {label}",
        actor_type="ai",
        actor_label=f"AI ({cfg.provider})",
        data={"analysis_id": str(a.id), "status": a.status},
    )
    await audit.record(
        db,
        "ai.analysis_completed",
        org_id=org.id,
        actor_type="system",
        actor_label="SENTINEL AI",
        resource_type="ai_analysis",
        resource_id=a.id,
        summary=f"{a.purpose}: {a.status}",
        metadata={"tokens": req.input_tokens + req.output_tokens, "issues": len(issues)},
    )
    return a


def _cited(output: dict[str, Any]) -> set[str]:
    refs: set[str] = set()

    def walk(v: Any, key: str = "") -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, k)
        elif isinstance(v, list):
            if key in ("evidence_refs", "supporting_evidence", "contradicting_evidence"):
                refs.update(str(r) for r in v)
            else:
                for x in v:
                    walk(x, key)

    walk(output)
    return refs


async def list_analyses(ctx: TenantContext, incident_id: uuid.UUID) -> list[AIAnalysis]:
    await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    return list(
        (
            await ctx.db.execute(
                select(AIAnalysis)
                .where(AIAnalysis.incident_id == incident_id)
                .order_by(AIAnalysis.created_at.desc())
                .limit(50)
            )
        ).scalars()
    )


async def get_analysis(ctx: TenantContext, incident_id: uuid.UUID, analysis_id: uuid.UUID) -> AIAnalysis:
    a = await ctx.db.get(AIAnalysis, analysis_id)
    if a is None or a.org_id != ctx.org_id or a.incident_id != incident_id:
        raise NotFound("Analysis not found")
    return a


async def feedback(
    ctx: TenantContext, incident_id: uuid.UUID, analysis_id: uuid.UUID, rating: str, comment: str
) -> AIAnalysis:
    a = await get_analysis(ctx, incident_id, analysis_id)
    a.feedback, a.feedback_comment, a.feedback_by = rating, comment or None, ctx.user_id
    await audit.record(
        ctx.db, "ai.feedback", ctx=ctx, resource_type="ai_analysis", resource_id=a.id, summary=rating
    )
    return a
