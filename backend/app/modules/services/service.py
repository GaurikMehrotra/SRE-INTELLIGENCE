"""Service registry, health aggregation, dependency discovery, topology and blast radius."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import rows_to_dict
from app.core.deps import TenantContext
from app.core.errors import Conflict, NotFound, QuotaExceeded, UpstreamUnavailable, ValidationFailed
from app.core.pagination import LIKE_ESCAPE, contains_pattern
from app.modules.alerts.models import Alert
from app.modules.audit import service as audit
from app.modules.incidents.models import OPEN_STATUSES, Incident, IncidentService
from app.modules.orgs import service as orgs
from app.modules.orgs.models import Organization, OrgQuota, Team
from app.modules.services.models import DependencyChange, Service, ServiceDependency, ServiceHealthSnapshot
from app.modules.services.schemas import (
    BlastRadius,
    DependencyChangeOut,
    DependencyOut,
    DiscoveryResult,
    GoldenSignals,
    ImpactedService,
    ServiceCreate,
    ServiceHealth,
    ServiceOut,
    ServiceUpdate,
    Topology,
    TopologyNode,
)
from app.modules.telemetry import service as telemetry
from app.modules.telemetry.schemas import TraceQuery

log = structlog.get_logger(__name__)
TIER_WEIGHT = {1: 4.0, 2: 3.0, 3: 2.0, 4: 1.0}
EDGE_STALE_AFTER = timedelta(minutes=30)

# Deterministic health thresholds (documented in docs/architecture/DOMAIN_RULES.md).
THRESHOLDS = {
    "error_rate_down": 0.5,
    "error_rate_degraded": 0.05,
    "latency_p95_degraded": 1.0,
    "cpu_degraded": 0.85,
    "memory_degraded": 0.85,
    "db_saturation_degraded": 0.9,
    "dependency_error_degraded": 0.2,
}


def now() -> datetime:
    return datetime.now(UTC)


async def get_service(db: AsyncSession, org_id: uuid.UUID, service_id: uuid.UUID) -> Service:
    svc = await db.get(Service, service_id)
    if svc is None or svc.org_id != org_id:
        raise NotFound("Service not found")
    return svc


async def services_by_name(db: AsyncSession, org_id: uuid.UUID) -> dict[str, Service]:
    rows = (await db.execute(select(Service).where(Service.org_id == org_id))).scalars().all()
    return {s.name: s for s in rows}


async def _counts(
    db: AsyncSession, org_id: uuid.UUID
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int], dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    inc = rows_to_dict(
        (
            await db.execute(
                select(IncidentService.service_id, func.count(func.distinct(Incident.id)))
                .join(Incident, Incident.id == IncidentService.incident_id)
                .where(IncidentService.org_id == org_id, Incident.status.in_(OPEN_STATUSES))
                .group_by(IncidentService.service_id)
            )
        ).all()
    )
    alr = rows_to_dict(
        (
            await db.execute(
                select(Alert.service_id, func.count())
                .where(Alert.org_id == org_id, Alert.status.in_(["firing", "acknowledged"]))
                .group_by(Alert.service_id)
            )
        ).all()
    )
    up = rows_to_dict(
        (
            await db.execute(
                select(ServiceDependency.target_service_id, func.count())
                .where(ServiceDependency.org_id == org_id, ServiceDependency.is_active.is_(True))
                .group_by(ServiceDependency.target_service_id)
            )
        ).all()
    )
    down = rows_to_dict(
        (
            await db.execute(
                select(ServiceDependency.source_service_id, func.count())
                .where(ServiceDependency.org_id == org_id, ServiceDependency.is_active.is_(True))
                .group_by(ServiceDependency.source_service_id)
            )
        ).all()
    )
    return inc, alr, up, down


async def list_services(
    ctx: TenantContext, *, q: str | None = None, status: str | None = None, team_id: uuid.UUID | None = None
) -> list[ServiceOut]:
    stmt = (
        select(Service, Team.name)
        .outerjoin(Team, Team.id == Service.team_id)
        .where(Service.org_id == ctx.org_id)
    )
    if q:
        stmt = stmt.where(
            Service.name.ilike(contains_pattern(q), escape=LIKE_ESCAPE)
            | Service.display_name.ilike(contains_pattern(q), escape=LIKE_ESCAPE)
        )
    if status:
        stmt = stmt.where(Service.status == status)
    if team_id:
        stmt = stmt.where(Service.team_id == team_id)
    rows = (await ctx.db.execute(stmt.order_by(Service.tier, Service.name))).all()
    inc, alr, up, down = await _counts(ctx.db, ctx.org_id)
    out = []
    for svc, team_name in rows:
        o = ServiceOut.model_validate(svc)
        o.team_name, o.open_incidents, o.firing_alerts = team_name, inc.get(svc.id, 0), alr.get(svc.id, 0)
        o.upstream_count, o.downstream_count = up.get(svc.id, 0), down.get(svc.id, 0)
        out.append(o)
    return out


async def service_out(ctx: TenantContext, svc: Service) -> ServiceOut:
    team = await ctx.db.get(Team, svc.team_id) if svc.team_id else None
    inc, alr, up, down = await _counts(ctx.db, ctx.org_id)
    o = ServiceOut.model_validate(svc)
    o.team_name = team.name if team else None
    o.open_incidents, o.firing_alerts = inc.get(svc.id, 0), alr.get(svc.id, 0)
    o.upstream_count, o.downstream_count = up.get(svc.id, 0), down.get(svc.id, 0)
    return o


async def _check_quota(db: AsyncSession, org_id: uuid.UUID) -> None:
    quota = await db.get(OrgQuota, org_id)
    count = int(
        (
            await db.execute(select(func.count()).select_from(Service).where(Service.org_id == org_id))
        ).scalar_one()
    )
    if quota and count >= quota.max_services:
        raise QuotaExceeded(f"Service limit reached ({quota.max_services})")


async def create_service(ctx: TenantContext, body: ServiceCreate) -> Service:
    await orgs.ensure_team(ctx.db, ctx.org_id, body.team_id)
    if (
        await ctx.db.execute(
            select(Service.id).where(Service.org_id == ctx.org_id, Service.name == body.name)
        )
    ).first():
        raise Conflict("A service with this name already exists", code="service_exists")
    await _check_quota(ctx.db, ctx.org_id)
    data = body.model_dump(mode="json")
    svc = Service(
        org_id=ctx.org_id, **{**data, "team_id": body.team_id, "display_name": body.display_name or body.name}
    )
    ctx.db.add(svc)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "service.created",
        ctx=ctx,
        resource_type="service",
        resource_id=svc.id,
        summary=f"Service {svc.name} registered",
    )
    return svc


async def update_service(ctx: TenantContext, service_id: uuid.UUID, body: ServiceUpdate) -> Service:
    svc = await get_service(ctx.db, ctx.org_id, service_id)
    data = body.model_dump(mode="json", exclude_unset=True, exclude={"clear_team", "team_id"})
    if body.team_id is not None:
        await orgs.ensure_team(ctx.db, ctx.org_id, body.team_id)
        svc.team_id = body.team_id
    elif body.clear_team:
        svc.team_id = None
    if body.is_sandbox is not None and body.is_sandbox != svc.is_sandbox and not ctx.can("org:update"):
        raise ValidationFailed("Only Owners/Administrators can change the sandbox flag")
    for k, v in data.items():
        setattr(svc, k, v)
    await audit.record(
        ctx.db,
        "service.updated",
        ctx=ctx,
        resource_type="service",
        resource_id=svc.id,
        summary=f"Service {svc.name} updated",
        metadata={"fields": sorted(data)},
    )
    return svc


async def delete_service(ctx: TenantContext, service_id: uuid.UUID) -> None:
    svc = await get_service(ctx.db, ctx.org_id, service_id)
    await ctx.db.delete(svc)
    await audit.record(
        ctx.db,
        "service.deleted",
        ctx=ctx,
        resource_type="service",
        resource_id=service_id,
        summary=f"Service {svc.name} deleted",
    )


# --- dependencies / topology ---------------------------------------------------------------------------
def _edge_out(e: ServiceDependency, names: dict[uuid.UUID, str]) -> DependencyOut:
    return DependencyOut(
        id=e.id,
        source_service_id=e.source_service_id,
        target_service_id=e.target_service_id,
        source=names.get(e.source_service_id, "?"),
        target=names.get(e.target_service_id, "?"),
        protocol=e.protocol,
        discovered_from=e.discovered_from,
        is_active=e.is_active,
        first_seen_at=e.first_seen_at,
        last_seen_at=e.last_seen_at,
        call_count=e.call_count,
        error_rate=e.error_rate,
        p95_ms=e.p95_ms,
        health=e.health,
    )


async def edges(db: AsyncSession, org_id: uuid.UUID, *, active_only: bool = True) -> list[ServiceDependency]:
    stmt = select(ServiceDependency).where(ServiceDependency.org_id == org_id)
    if active_only:
        stmt = stmt.where(ServiceDependency.is_active.is_(True))
    return list((await db.execute(stmt)).scalars().all())


async def topology(ctx: TenantContext) -> Topology:
    services = await list_services(ctx)
    names = {s.id: s.name for s in services}
    return Topology(
        nodes=[
            TopologyNode(
                id=s.id,
                name=s.name,
                display_name=s.display_name or s.name,
                kind=s.kind,
                tier=s.tier,
                status=s.status,
                team_name=s.team_name,
                open_incidents=s.open_incidents,
                firing_alerts=s.firing_alerts,
            )
            for s in services
        ],
        edges=[_edge_out(e, names) for e in await edges(ctx.db, ctx.org_id)],
        generated_at=now(),
    )


async def service_dependencies(ctx: TenantContext, service_id: uuid.UUID) -> list[DependencyOut]:
    names = {
        s.id: s.name
        for s in (await ctx.db.execute(select(Service).where(Service.org_id == ctx.org_id))).scalars()
    }
    rows = [
        e
        for e in await edges(ctx.db, ctx.org_id, active_only=False)
        if service_id in (e.source_service_id, e.target_service_id)
    ]
    return [_edge_out(e, names) for e in rows]


async def add_dependency(
    ctx: TenantContext, source_id: uuid.UUID, target_id: uuid.UUID, protocol: str
) -> DependencyOut:
    if source_id == target_id:
        raise ValidationFailed("A service cannot depend on itself")
    src = await get_service(ctx.db, ctx.org_id, source_id)
    tgt = await get_service(ctx.db, ctx.org_id, target_id)
    existing = (
        await ctx.db.execute(
            select(ServiceDependency).where(
                ServiceDependency.org_id == ctx.org_id,
                ServiceDependency.source_service_id == source_id,
                ServiceDependency.target_service_id == target_id,
            )
        )
    ).scalar_one_or_none()
    if existing and existing.is_active:
        raise Conflict("Dependency already exists")
    t = now()
    if existing:
        existing.is_active, existing.last_seen_at, existing.discovered_from = True, t, "manual"
        edge = existing
    else:
        edge = ServiceDependency(
            org_id=ctx.org_id,
            source_service_id=source_id,
            target_service_id=target_id,
            protocol=protocol,
            discovered_from="manual",
            first_seen_at=t,
            last_seen_at=t,
        )
        ctx.db.add(edge)
    ctx.db.add(
        DependencyChange(
            org_id=ctx.org_id,
            source_service_id=source_id,
            target_service_id=target_id,
            change="added",
            detected_at=t,
            details={"by": "manual"},
        )
    )
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "dependency.added",
        ctx=ctx,
        resource_type="dependency",
        resource_id=edge.id,
        summary=f"Dependency {src.name} → {tgt.name} added manually",
    )
    return _edge_out(edge, {src.id: src.name, tgt.id: tgt.name})


async def remove_dependency(ctx: TenantContext, dependency_id: uuid.UUID) -> None:
    edge = await ctx.db.get(ServiceDependency, dependency_id)
    if edge is None or edge.org_id != ctx.org_id:
        raise NotFound("Dependency not found")
    edge.is_active = False
    ctx.db.add(
        DependencyChange(
            org_id=ctx.org_id,
            source_service_id=edge.source_service_id,
            target_service_id=edge.target_service_id,
            change="removed",
            detected_at=now(),
            details={"by": "manual"},
        )
    )
    await audit.record(
        ctx.db,
        "dependency.removed",
        ctx=ctx,
        resource_type="dependency",
        resource_id=edge.id,
        summary="Dependency removed manually",
    )


async def dependency_changes(ctx: TenantContext, limit: int = 100) -> list[DependencyChangeOut]:
    names = {
        s.id: s.name
        for s in (await ctx.db.execute(select(Service).where(Service.org_id == ctx.org_id))).scalars()
    }
    rows = (
        await ctx.db.execute(
            select(DependencyChange)
            .where(DependencyChange.org_id == ctx.org_id)
            .order_by(DependencyChange.detected_at.desc())
            .limit(limit)
        )
    ).scalars()
    return [
        DependencyChangeOut(
            id=r.id,
            source=names.get(r.source_service_id, "?"),
            target=names.get(r.target_service_id, "?"),
            change=r.change,
            detected_at=r.detected_at,
            details=r.details,
        )
        for r in rows
    ]


# --- blast radius --------------------------------------------------------------------------------------
def _bfs(
    start: uuid.UUID, adjacency: dict[uuid.UUID, set[uuid.UUID]], services: dict[uuid.UUID, Service]
) -> list[ImpactedService]:
    seen = {start: [services[start].name]}
    queue: deque[tuple[uuid.UUID, int]] = deque([(start, 0)])
    out: list[ImpactedService] = []
    while queue:
        node, depth = queue.popleft()
        for nxt in sorted(
            adjacency.get(node, set()), key=lambda i: services[i].name if i in services else ""
        ):
            if nxt in seen or nxt not in services:
                continue
            seen[nxt] = [*seen[node], services[nxt].name]
            svc = services[nxt]
            out.append(
                ImpactedService(
                    service_id=nxt,
                    name=svc.name,
                    tier=svc.tier,
                    depth=depth + 1,
                    path=seen[nxt],
                    status=svc.status,
                )
            )
            queue.append((nxt, depth + 1))
    return out


async def blast_radius(db: AsyncSession, org_id: uuid.UUID, service_id: uuid.UUID) -> BlastRadius:
    services = {
        s.id: s for s in (await db.execute(select(Service).where(Service.org_id == org_id))).scalars()
    }
    if service_id not in services:
        raise NotFound("Service not found")
    callers: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    callees: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for e in await edges(db, org_id):
        callees[e.source_service_id].add(e.target_service_id)
        callers[e.target_service_id].add(e.source_service_id)
    upstream = _bfs(service_id, callers, services)
    downstream = _bfs(service_id, callees, services)
    score = sum((1.0 / i.depth) * TIER_WEIGHT.get(i.tier, 1.0) for i in upstream)
    return BlastRadius(
        service_id=service_id,
        name=services[service_id].name,
        upstream_impact=upstream,
        downstream_suspects=downstream,
        impact_score=round(score, 2),
    )


async def neighbours(db: AsyncSession, org_id: uuid.UUID, service_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    out: set[uuid.UUID] = set()
    for e in await edges(db, org_id):
        if e.source_service_id in service_ids:
            out.add(e.target_service_id)
        if e.target_service_id in service_ids:
            out.add(e.source_service_id)
    return out - service_ids


# --- health ---------------------------------------------------------------------------------------------
def classify(sig: GoldenSignals, dep_errors: dict[str, float], kind: str) -> tuple[str, list[str]]:
    """Deterministic health classification from golden signals."""
    t = THRESHOLDS
    reasons: list[str] = []
    if sig.up is not None and sig.up < 1:
        return "down", ["Prometheus cannot scrape the service (up == 0)"]
    if sig.error_rate is not None and sig.error_rate >= t["error_rate_down"]:
        return "down", [f"Error rate {sig.error_rate:.0%} ≥ {t['error_rate_down']:.0%}"]
    if sig.error_rate is not None and sig.error_rate > t["error_rate_degraded"]:
        reasons.append(f"Error rate {sig.error_rate:.1%} > {t['error_rate_degraded']:.0%}")
    if sig.latency_p95 is not None and sig.latency_p95 > t["latency_p95_degraded"]:
        reasons.append(f"p95 latency {sig.latency_p95:.2f}s > {t['latency_p95_degraded']}s")
    if sig.cpu_usage is not None and sig.cpu_usage > t["cpu_degraded"]:
        reasons.append(f"CPU {sig.cpu_usage:.2f} cores > {t['cpu_degraded']}")
    if sig.memory_utilization is not None and sig.memory_utilization > t["memory_degraded"]:
        reasons.append(f"Memory {sig.memory_utilization:.0%} of limit")
    if (
        sig.db_connections_saturation is not None
        and sig.db_connections_saturation > t["db_saturation_degraded"]
    ):
        reasons.append(f"DB pool {sig.db_connections_saturation:.0%} in use")
    for target, rate in sorted(dep_errors.items()):
        if rate > t["dependency_error_degraded"]:
            reasons.append(f"Calls to {target} failing at {rate:.0%}")
    if reasons:
        return "degraded", reasons
    has_data = any(v is not None for v in sig.model_dump().values()) or bool(dep_errors)
    return ("healthy" if has_data else "unknown"), ([] if has_data else ["No telemetry for this service"])


_HEALTH_SIGNALS = [
    "request_rate",
    "error_rate",
    "latency_p50",
    "latency_p95",
    "latency_p99",
    "cpu_usage",
    "memory_usage",
    "memory_utilization",
    "db_connections_saturation",
    "queue_depth",
    "up",
]


async def collect_signals(
    tel: telemetry.Telemetry, names: list[str] | None
) -> tuple[dict[str, GoldenSignals], dict[tuple[str, str], tuple[float | None, float | None]], bool]:
    """Instant golden signals for many services in one query per signal. Returns (per-service, per-edge, ok)."""
    per: dict[str, dict[str, float | None]] = defaultdict(dict)
    ok = True

    async def one(sig: str) -> None:
        nonlocal ok
        try:
            for labels, value in await tel.metric_instant(sig, names, 120):
                if labels.get("service"):
                    per[labels["service"]][sig] = value
        except UpstreamUnavailable:
            ok = False

    await asyncio.gather(*(one(s) for s in _HEALTH_SIGNALS))
    edge: dict[tuple[str, str], tuple[float | None, float | None]] = {}
    try:
        errs = await tel.metric_instant("dependency_error_rate", names, 120)
        lats = {
            (lab.get("service", ""), lab.get("target", "")): v
            for lab, v in await tel.metric_instant("dependency_latency_p95", names, 120)
        }
        for lab, v in errs:
            key = (lab.get("service", ""), lab.get("target", ""))
            edge[key] = (v, lats.get(key))
    except UpstreamUnavailable:
        ok = False
    return {k: GoldenSignals(**v) for k, v in per.items()}, edge, ok


async def service_health(ctx: TenantContext, service_id: uuid.UUID) -> ServiceHealth:
    svc = await get_service(ctx.db, ctx.org_id, service_id)
    tel = await telemetry.for_org(ctx.db, ctx.org)
    try:
        signals, edge_stats, ok = await collect_signals(
            tel, None if svc.kind != "application" else [svc.name]
        )
    finally:
        await tel.aclose()
    sig = signals.get(svc.name, GoldenSignals())
    outgoing = {t: v for (s, t), (v, _) in edge_stats.items() if s == svc.name and v is not None}
    incoming = {s: v for (s, t), (v, _) in edge_stats.items() if t == svc.name and v is not None}
    if svc.kind != "application" and incoming:  # databases / external APIs: judged by their callers
        worst = max(incoming.values())
        sig.error_rate = worst
    status, reasons = classify(sig, outgoing, svc.kind)
    deps_out = [
        {"target": t, "error_rate": v, "p95_seconds": edge_stats[(svc.name, t)][1]}
        for t, v in sorted(outgoing.items())
    ]
    return ServiceHealth(
        service_id=svc.id,
        name=svc.name,
        status=status if ok else "unknown",
        reasons=reasons if ok else ["Telemetry backend unavailable"],
        signals=sig,
        dependencies=deps_out,
        evaluated_at=now(),
        telemetry_available=ok,
    )


async def refresh_org_health(db: AsyncSession, org: Organization) -> dict[str, str]:
    """Worker job: recompute status of every service, edge health, versions and write snapshots."""
    services = await services_by_name(db, org.id)
    if not services:
        return {}
    tel = await telemetry.for_org(db, org)
    try:
        signals, edge_stats, ok = await collect_signals(tel, None)
        versions = await tel.versions() if ok else {}
    except UpstreamUnavailable:
        signals, edge_stats, ok, versions = {}, {}, False, {}
    finally:
        await tel.aclose()
    t = now()
    result: dict[str, str] = {}
    incoming: dict[str, list[float]] = defaultdict(list)
    for (_, target), (v, _) in edge_stats.items():
        if v is not None:
            incoming[target].append(v)
    for name, svc in services.items():
        sig = signals.get(name, GoldenSignals())
        outgoing = {tg: v for (s, tg), (v, _) in edge_stats.items() if s == name and v is not None}
        if svc.kind != "application" and incoming.get(name):
            sig.error_rate = max(incoming[name])
        status, reasons = (
            classify(sig, outgoing, svc.kind) if ok else ("unknown", ["Telemetry backend unavailable"])
        )
        if svc.status != status:
            log.info("service_status_changed", service=name, old=svc.status, new=status)
        svc.status, svc.status_reason, svc.status_updated_at = status, "; ".join(reasons) or None, t
        if versions.get(name):
            svc.current_version = versions[name]
        if any(v is not None for v in sig.model_dump().values()):
            svc.last_seen_at = t
        result[name] = status
        db.add(
            ServiceHealthSnapshot(
                org_id=org.id,
                service_id=svc.id,
                captured_at=t,
                status=status,
                request_rate=sig.request_rate,
                error_rate=sig.error_rate,
                p95_ms=sig.latency_p95 * 1000 if sig.latency_p95 is not None else None,
                cpu=sig.cpu_usage,
                memory_bytes=sig.memory_usage,
            )
        )
    by_id = {s.id: s.name for s in services.values()}
    for e in await edges(db, org.id):
        key = (by_id.get(e.source_service_id, ""), by_id.get(e.target_service_id, ""))
        if key in edge_stats:
            err, p95 = edge_stats[key]
            e.error_rate = err
            e.p95_ms = p95 * 1000 if p95 is not None else None
            e.health = (
                ("degraded" if (err or 0) > THRESHOLDS["dependency_error_degraded"] else "healthy")
                if err is not None
                else "unknown"
            )
            e.health_updated_at = t
    return result


async def health_history(ctx: TenantContext, service_id: uuid.UUID, hours: int = 6) -> list[dict[str, Any]]:
    await get_service(ctx.db, ctx.org_id, service_id)
    rows = (
        await ctx.db.execute(
            select(ServiceHealthSnapshot)
            .where(
                ServiceHealthSnapshot.org_id == ctx.org_id,
                ServiceHealthSnapshot.service_id == service_id,
                ServiceHealthSnapshot.captured_at >= now() - timedelta(hours=hours),
            )
            .order_by(ServiceHealthSnapshot.captured_at)
        )
    ).scalars()
    return [
        {
            "t": r.captured_at,
            "status": r.status,
            "request_rate": r.request_rate,
            "error_rate": r.error_rate,
            "p95_ms": r.p95_ms,
            "cpu": r.cpu,
            "memory_bytes": r.memory_bytes,
        }
        for r in rows
    ]


# --- discovery ------------------------------------------------------------------------------------------
def _infer_kind(span_attrs: dict[str, Any], peer: str) -> str:
    if span_attrs.get("db.system"):
        return "database"
    if span_attrs.get("messaging.system"):
        return "queue"
    if span_attrs.get("sentinel.dependency.kind") == "external":
        return "external_api"
    if "gateway" in peer:
        return "gateway"
    return "application"


async def discover_dependencies(
    db: AsyncSession, org: Organization, *, lookback_minutes: int = 15, max_traces: int = 40
) -> DiscoveryResult:
    """Derive caller → callee edges from sampled traces (CLIENT spans' peer.service + cross-service parents)."""
    tel = await telemetry.for_org(db, org)
    end = now()
    start = end - timedelta(minutes=lookback_minutes)
    try:
        found = await tel.search_traces(TraceQuery(start=start, end=end, limit=max_traces))
        errors = await tel.search_traces(TraceQuery(start=start, end=end, status="error", limit=10))
        ids = list(dict.fromkeys([t.trace_id for t in found.traces + errors.traces]))[:max_traces]
        sem = asyncio.Semaphore(6)

        async def fetch(tid: str) -> Any:
            async with sem:
                try:
                    return await tel.trace(tid)
                except (NotFound, UpstreamUnavailable):
                    return None

        traces = [t for t in await asyncio.gather(*(fetch(i) for i in ids)) if t is not None]
    finally:
        await tel.aclose()

    seen: dict[tuple[str, str], dict[str, Any]] = {}
    kinds: dict[str, str] = {}
    for tr in traces:
        by_id = {s.span_id: s for s in tr.spans}
        for s in tr.spans:
            kinds.setdefault(s.service, "gateway" if "gateway" in s.service else "application")
            if s.peer_service and s.kind in ("client", "producer"):
                key = (s.service, str(s.peer_service))
                proto = (
                    "sql" if s.attributes.get("db.system") else ("queue" if s.kind == "producer" else "http")
                )
                seen.setdefault(key, {"count": 0, "protocol": proto})["count"] += 1
                kinds.setdefault(str(s.peer_service), _infer_kind(s.attributes, str(s.peer_service)))
            parent = by_id.get(s.parent_span_id or "")
            if parent and parent.service != s.service and s.kind in ("server", "consumer"):
                caller = parent.service
                # Skip the duplicate edge already represented by the caller's CLIENT span.
                if parent.peer_service == s.service and parent.kind == "client":
                    continue
                key = (caller, s.service)
                proto = "queue" if s.kind == "consumer" else "http"
                seen.setdefault(key, {"count": 0, "protocol": proto})["count"] += 1

    services = await services_by_name(db, org.id)
    quota = await db.get(OrgQuota, org.id)
    discovered: list[str] = []
    t = now()
    for name, kind in sorted(kinds.items()):
        if name in services or not telemetry_name_ok(name):
            continue
        if quota and len(services) >= quota.max_services:
            log.warning("discovery_quota_reached", org=str(org.id))
            break
        svc = Service(
            org_id=org.id,
            name=name,
            display_name=name,
            kind=kind,
            discovered=True,
            tier=3,
            environment="production",
            last_seen_at=t,
        )
        db.add(svc)
        await db.flush()
        services[name] = svc
        discovered.append(name)

    existing = {
        (e.source_service_id, e.target_service_id): e for e in await edges(db, org.id, active_only=False)
    }
    added = reactivated = deactivated = 0
    seen_ids: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for (src, tgt), info in seen.items():
        if src not in services or tgt not in services or src == tgt:
            continue
        edge_key = (services[src].id, services[tgt].id)
        seen_ids.add(edge_key)
        edge = existing.get(edge_key)
        if edge is None:
            db.add(
                ServiceDependency(
                    org_id=org.id,
                    source_service_id=edge_key[0],
                    target_service_id=edge_key[1],
                    protocol=info["protocol"],
                    discovered_from="trace",
                    first_seen_at=t,
                    last_seen_at=t,
                    call_count=info["count"],
                )
            )
            db.add(
                DependencyChange(
                    org_id=org.id,
                    source_service_id=edge_key[0],
                    target_service_id=edge_key[1],
                    change="added",
                    detected_at=t,
                    details={"by": "trace_discovery", "observed_calls": info["count"]},
                )
            )
            added += 1
        else:
            edge.last_seen_at, edge.call_count = t, info["count"]
            if not edge.is_active:
                edge.is_active = True
                db.add(
                    DependencyChange(
                        org_id=org.id,
                        source_service_id=edge_key[0],
                        target_service_id=edge_key[1],
                        change="reactivated",
                        detected_at=t,
                        details={"by": "trace_discovery"},
                    )
                )
                reactivated += 1
    if traces:  # only age out edges when discovery actually saw traffic
        for old_key, edge in existing.items():
            if (
                edge.is_active
                and edge.discovered_from == "trace"
                and old_key not in seen_ids
                and t - edge.last_seen_at > EDGE_STALE_AFTER
            ):
                edge.is_active = False
                db.add(
                    DependencyChange(
                        org_id=org.id,
                        source_service_id=old_key[0],
                        target_service_id=old_key[1],
                        change="removed",
                        detected_at=t,
                        details={"by": "trace_discovery", "reason": "not observed for 30 minutes"},
                    )
                )
                deactivated += 1
    return DiscoveryResult(
        traces_examined=len(traces),
        edges_seen=len(seen),
        edges_added=added,
        edges_reactivated=reactivated,
        edges_deactivated=deactivated,
        services_discovered=discovered,
    )


def telemetry_name_ok(name: str) -> bool:
    from app.modules.telemetry.catalog import NAME_RE

    return bool(NAME_RE.match(name))
