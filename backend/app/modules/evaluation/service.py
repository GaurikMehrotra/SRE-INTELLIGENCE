"""Evaluation runs: dataset listing, run creation (queued to the ``evaluation`` worker), execution,
history and comparison."""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import after_commit, session_scope
from app.core.deps import TenantContext
from app.core.errors import Conflict, NotFound, QuotaExceeded, ValidationFailed
from app.core.logging import get_logger
from app.modules.ai import prompts, validation
from app.modules.ai import service as ai
from app.modules.ai.models import AIRequest
from app.modules.ai.providers import registry
from app.modules.ai.providers.base import ProviderError
from app.modules.audit import service as audit
from app.modules.evaluation import dataset, live, metrics, replay
from app.modules.evaluation.models import EvaluationResult, EvaluationRun
from app.modules.evaluation.schemas import Comparison, DatasetOut, RunCreate, ScenarioSummary
from app.modules.orgs import flags
from app.modules.orgs.models import OrgQuota

log = get_logger(__name__)


def now() -> datetime:
    return datetime.now(UTC)


def list_datasets() -> list[DatasetOut]:
    out = []
    for v in dataset.versions():
        ds = dataset.load(v)
        out.append(
            DatasetOut(
                version=ds.manifest.version,
                title=ds.manifest.title,
                description=ds.manifest.description,
                created=ds.manifest.created,
                scenarios=[
                    ScenarioSummary(
                        id=s.id,
                        title=s.title,
                        category=s.category,
                        description=s.description,
                        chaos_scenario=s.chaos_scenario,
                        tags=s.tags,
                        should_abstain=s.expected.should_abstain,
                        root_cause_service=s.expected.root_cause_service,
                    )
                    for s in ds.scenarios
                ],
            )
        )
    return out


async def create_run(ctx: TenantContext, body: RunCreate, *, enqueue: bool = True) -> EvaluationRun:
    await flags.require(ctx.db, ctx.org_id, "evaluation")
    ds = dataset.load(body.dataset_version)
    ids = body.scenario_ids or [s.id for s in ds.scenarios]
    for sid in ids:
        ds.get(sid)
    if len(set(ids)) != len(ids):
        raise ValidationFailed("Duplicate scenario ids")
    if body.mode == "live":
        busy = (
            await ctx.db.execute(
                select(EvaluationRun.id).where(
                    EvaluationRun.org_id == ctx.org_id,
                    EvaluationRun.status.in_(("queued", "running")),
                    EvaluationRun.config["mode"].astext == "live",
                )
            )
        ).first()
        if busy:
            raise Conflict(
                "A live evaluation is already running for this organisation", code="evaluation_busy"
            )
    if body.include_ai:
        cfg = await registry.resolve_config(ctx.db, ctx.org_id)
        if not cfg.enabled:
            raise ValidationFailed(
                "AI metrics need an LLM provider; configure one or run without include_ai", code="ai_disabled"
            )
    run = EvaluationRun(
        org_id=ctx.org_id,
        dataset_version=ds.manifest.version,
        scenario_ids=ids,
        status="queued",
        triggered_by=ctx.user_id,
        config={"mode": body.mode, "include_ai": body.include_ai},
        summary={},
        notes=body.notes,
    )
    ctx.db.add(run)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "evaluation.run_created",
        ctx=ctx,
        resource_type="evaluation_run",
        resource_id=run.id,
        summary=f"{body.mode} run of {len(ids)} scenario(s) from {ds.manifest.version}",
    )
    if enqueue:
        org_id, run_id = str(ctx.org_id), str(run.id)

        def _send() -> None:
            from app.workers.celery_app import celery_app

            celery_app.send_task("sentinel.evaluation.run", args=[org_id, run_id])

        after_commit(ctx.db, _send)
    return run


async def cancel_run(ctx: TenantContext, run_id: uuid.UUID) -> EvaluationRun:
    run = await _get(ctx.db, ctx.org_id, run_id)
    if run.status not in ("queued", "running"):
        raise Conflict("Only queued or running evaluations can be cancelled", code="evaluation_finished")
    run.status = "cancelling" if run.status == "running" else "cancelled"
    if run.status == "cancelled":
        run.finished_at = now()
    await audit.record(
        ctx.db, "evaluation.run_cancelled", ctx=ctx, resource_type="evaluation_run", resource_id=run.id
    )
    return run


async def _replay_ai(
    db: AsyncSession,
    org_id: uuid.UUID,
    user_id: uuid.UUID | None,
    r: replay.ReplayResult,
    sc: dataset.Scenario,
) -> None:
    """Run the production prompt → provider → repair → validation path over the replay evidence pack."""
    cfg = await registry.resolve_config(db, org_id)
    if not cfg.enabled or r.pack is None:
        r.details["ai"] = "skipped: no LLM provider configured"
        return
    s = get_settings()
    quota = await db.get(OrgQuota, org_id)
    max_out = min(cfg.max_output_tokens, quota.ai_max_output_tokens if quota else cfg.max_output_tokens)
    system = prompts.system_prompt()
    user, _ = prompts.user_prompt(
        r.pack,
        "hypotheses",
        "What is the most likely origin of this incident?",
        max_chars=s.llm_max_input_chars,
    )
    req = AIRequest(
        org_id=org_id,
        user_id=user_id,
        incident_id=None,
        purpose="evaluation",
        provider=cfg.provider,
        model=cfg.model,
        status="running",
        created_at=now(),
        prompt_chars=len(system) + len(user),
        prompt_hash=hashlib.sha256((system + user).encode()).hexdigest(),
    )
    db.add(req)
    t0 = time.perf_counter()
    provider = None
    output: dict[str, Any] | None = None
    issues: list[dict[str, Any]] = []
    try:
        await ai.check_budget(db, org_id, cfg, req.prompt_chars // 4, max_out)
        provider = registry.build(cfg)
        mr = await ai.run_model(provider, system, user, "hypotheses", max_out)
        issues += mr.issues
        output, v_issues = validation.validate("hypotheses", mr.parsed, r.pack)
        issues += v_issues
        req.attempts, req.input_tokens, req.output_tokens = mr.attempts, mr.input_tokens, mr.output_tokens
        req.cost_usd = ai._cost(cfg, mr.input_tokens, mr.output_tokens)
        req.status = "succeeded"
    except validation.ParseFailure as exc:
        req.status, req.error = "invalid_output", str(exc)[:2000]
    except ProviderError as exc:
        req.status, req.error = "provider_error", str(exc)[:2000]
    except QuotaExceeded as exc:
        req.status, req.error = "budget_exceeded", exc.message
    finally:
        if provider is not None:
            await provider.aclose()
    req.latency_ms = int((time.perf_counter() - t0) * 1000)
    req.validation_issues = issues
    cited = ai._cited(output) if output else set()
    r.metrics.update(
        metrics.ai_metrics(
            output,
            issues,
            cited_total=len(cited),
            expected_service=sc.expected.root_cause_service,
            should_abstain=sc.expected.should_abstain,
        )
    )
    if req.status == "succeeded":
        r.metrics["ai_latency_ms"] = float(req.latency_ms)
        r.metrics["ai_cost_usd"] = float(req.cost_usd)
        r.metrics["ai_tokens"] = float(req.input_tokens + req.output_tokens)
    r.details["ai"] = {
        "status": req.status,
        "error": req.error,
        "abstained": bool(output and output.get("abstained")),
        "hypotheses": [h.get("statement") for h in (output or {}).get("hypotheses", [])][:3],
        "issues": issues[:20],
    }


async def execute(org_id: uuid.UUID, run_id: uuid.UUID, *, live_cfg: live.LiveConfig | None = None) -> str:
    """Worker entry. Each scenario commits its own result so progress is visible while the run is going."""
    async with session_scope(org_id=org_id) as db:
        run = await db.get(EvaluationRun, run_id)
        if run is None or run.status != "queued":
            return run.status if run else "missing"
        run.status, run.started_at = "running", now()
        ds_version, ids, cfg = run.dataset_version, list(run.scenario_ids), dict(run.config)
        user_id = run.triggered_by
    try:
        ds = dataset.load(ds_version)
    except (NotFound, ValidationFailed) as exc:
        return await _finish(org_id, run_id, "failed", error=str(exc))
    mode, include_ai = cfg.get("mode", "replay"), bool(cfg.get("include_ai"))
    lcfg = live_cfg or live.LiveConfig(include_ai=include_ai)
    for sid in ids:
        async with session_scope(org_id=org_id) as db:
            current = await db.get(EvaluationRun, run_id)
            if current is None or current.status == "cancelling":
                return await _finish(org_id, run_id, "cancelled")
        sc = ds.get(sid)
        started = now()
        status: str = "error"
        m: dict[str, Any] = {}
        details: dict[str, Any] = {}
        inc_id: uuid.UUID | None = None
        try:
            if mode == "live":
                m, details, inc_id = await live.run(org_id, sc, lcfg)
            else:
                r = replay.run(sc)
                if include_ai:
                    async with session_scope(org_id=org_id) as db:
                        await _replay_ai(db, org_id, user_id, r, sc)
                m, details = r.metrics, r.details
            ok = metrics.passed(
                m, should_detect=sc.expected.should_detect, should_abstain=sc.expected.should_abstain
            )
            status = "passed" if ok else "failed"
        except live.LiveUnavailable as exc:
            details = {"error": str(exc)}
        except Exception as exc:  # one broken scenario must not abort the run
            log.exception("evaluation_scenario_failed", scenario=sid)
            details = {"error": f"{type(exc).__name__}: {str(exc)[:500]}"}
        async with session_scope(org_id=org_id) as db:
            db.add(
                EvaluationResult(
                    org_id=org_id,
                    run_id=run_id,
                    scenario_id=sid,
                    category=sc.category,
                    status=status,
                    metrics=m,
                    details=details,
                    incident_id=inc_id,
                    started_at=started,
                    finished_at=now(),
                )
            )
    return await _finish(org_id, run_id, "completed")


async def _finish(org_id: uuid.UUID, run_id: uuid.UUID, status: str, *, error: str | None = None) -> str:
    async with session_scope(org_id=org_id) as db:
        run = await db.get(EvaluationRun, run_id)
        if run is None:
            return "missing"
        rows = list(
            (await db.execute(select(EvaluationResult).where(EvaluationResult.run_id == run_id))).scalars()
        )
        run.summary = metrics.aggregate(
            [{"status": r.status, "category": r.category, "metrics": r.metrics} for r in rows]
        )
        run.status, run.error, run.finished_at = status, error, now()
        await audit.record(
            db,
            "evaluation.run_finished",
            org_id=org_id,
            actor_type="system",
            actor_label="SENTINEL evaluation",
            resource_type="evaluation_run",
            resource_id=run_id,
            summary=f"{status}: {run.summary.get('passed', 0)}/{run.summary.get('scenarios', 0)} passed",
        )
        return status


async def _get(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> EvaluationRun:
    run = await db.get(EvaluationRun, run_id)
    if run is None or run.org_id != org_id:
        raise NotFound("Evaluation run not found")
    return run


async def list_runs(ctx: TenantContext, limit: int = 50) -> list[EvaluationRun]:
    return list(
        (
            await ctx.db.execute(
                select(EvaluationRun)
                .where(EvaluationRun.org_id == ctx.org_id)
                .order_by(EvaluationRun.created_at.desc())
                .limit(limit)
            )
        ).scalars()
    )


async def get_run(ctx: TenantContext, run_id: uuid.UUID) -> tuple[EvaluationRun, list[EvaluationResult]]:
    run = await _get(ctx.db, ctx.org_id, run_id)
    rows = list(
        (
            await ctx.db.execute(
                select(EvaluationResult)
                .where(EvaluationResult.run_id == run_id)
                .order_by(EvaluationResult.started_at)
            )
        ).scalars()
    )
    return run, rows


async def compare(ctx: TenantContext, base_id: uuid.UUID, target_id: uuid.UUID) -> Comparison:
    from app.modules.evaluation.schemas import MetricDelta, RunOut, ScenarioChange

    base, base_rows = await get_run(ctx, base_id)
    target, target_rows = await get_run(ctx, target_id)
    b = {r.scenario_id: r.status for r in base_rows}
    t = {r.scenario_id: r.status for r in target_rows}
    return Comparison(
        base=RunOut.model_validate(base),
        target=RunOut.model_validate(target),
        metrics=[MetricDelta(**row) for row in metrics.compare(base.summary, target.summary)],
        scenarios=[
            ScenarioChange(scenario_id=s, base=b.get(s), target=t.get(s)) for s in sorted(set(b) | set(t))
        ],
    )
