"""Read-only diagnostic actions. Each returns (summary, bounded JSON result)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.deps import TenantContext
from app.core.errors import NotFound
from app.modules.deployments import service as deployments
from app.modules.services import service as services
from app.modules.services.models import Service
from app.modules.telemetry import catalog
from app.modules.telemetry import service as telemetry
from app.modules.telemetry.schemas import LogQuery, MetricQuery, TraceQuery


async def _svc(ctx: TenantContext, name: str) -> Service:
    svc = (
        await ctx.db.execute(select(Service).where(Service.org_id == ctx.org_id, Service.name == name))
    ).scalar_one_or_none()
    if svc is None:
        raise NotFound(f"Service {name!r} is not registered")
    return svc


async def run(ctx: TenantContext, action_type: str, p: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    t = datetime.now(UTC)
    if action_type == "recent_deployments":
        sid = (await _svc(ctx, p["service"])).id if p.get("service") else None
        rows = await deployments.list_deployments(
            ctx.db, ctx.org_id, service_id=sid, since=t - timedelta(hours=p.get("hours", 6))
        )
        items = [
            {
                "service": d.service_name,
                "version": d.version,
                "previous_version": d.previous_version,
                "status": d.status,
                "at": (d.finished_at or d.started_at).isoformat(),
            }
            for d in rows[:50]
        ]
        return f"{len(items)} deployment(s) in the last {p.get('hours', 6)}h", {"deployments": items}
    svc = await _svc(ctx, p["service"])
    if action_type == "check_service_health":
        h = await services.service_health(ctx, svc.id)
        return f"{svc.name} is {h.status}: {'; '.join(h.reasons) or 'no issues'}", h.model_dump(mode="json")
    if action_type == "blast_radius":
        br = await services.blast_radius(ctx.db, ctx.org_id, svc.id)
        return (
            f"{len(br.upstream_impact)} upstream service(s) affected if {svc.name} fails; "
            f"impact score {br.impact_score}"
        ), br.model_dump(mode="json")
    if action_type == "check_dependencies":
        h = await services.service_health(ctx, svc.id)
        bad = [d for d in h.dependencies if (d.get("error_rate") or 0) > 0.05]
        return (
            f"{len(h.dependencies)} dependency edge(s), {len(bad)} failing >5%"
            if h.telemetry_available
            else "Telemetry unavailable"
        ), {"dependencies": h.dependencies, "telemetry_available": h.telemetry_available}
    tel = await telemetry.for_org(ctx.db, ctx.org)
    try:
        if action_type == "query_metrics":
            if p.get("signal") not in catalog.SIGNALS:
                raise NotFound("Unknown signal")
            start = t - timedelta(minutes=p.get("minutes", 60))
            res = await tel.metric_range(
                MetricQuery(
                    signal=p["signal"],
                    services=[svc.name],
                    start=start,
                    end=t,
                    step_seconds=max(15, p.get("minutes", 60) * 60 // 120),
                )
            )
            vals = [pt.v for s in res.series for pt in s.points if pt.v is not None]
            summary = (
                f"{res.label} for {svc.name}: min {min(vals):.4g}, max {max(vals):.4g}, last {vals[-1]:.4g}"
                if vals
                else f"No {res.label.lower()} data for {svc.name}"
            )
            return summary, res.model_dump(mode="json")
        if action_type == "query_logs":
            logs = await tel.logs(
                LogQuery(
                    services=[svc.name],
                    start=t - timedelta(minutes=p.get("minutes", 30)),
                    end=t,
                    severities=p.get("severities") or ["ERROR", "FATAL"],
                    text=p.get("text"),
                    limit=100,
                )
            )
            return f"{len(logs.entries)} log line(s) for {svc.name}", logs.model_dump(mode="json")
        if action_type == "search_traces":
            found = await tel.search_traces(
                TraceQuery(
                    services=[svc.name],
                    start=t - timedelta(minutes=p.get("minutes", 30)),
                    end=t,
                    status=p.get("status", "error"),
                    min_duration_ms=p.get("min_duration_ms"),
                    limit=20,
                )
            )
            return f"{len(found.traces)} trace(s) for {svc.name}", found.model_dump(mode="json")
    finally:
        await tel.aclose()
    raise NotFound(f"Unknown diagnostic {action_type}")
