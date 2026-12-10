"""Tenant-scoped telemetry access: backend resolution, bounded queries, parsing and redaction."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.core.errors import NotFound, UpstreamUnavailable, ValidationFailed
from app.core.redaction import injection_scan, redact_text, redact_value
from app.core.redis import get_redis
from app.modules.admin.models import Integration
from app.modules.orgs.models import Organization, OrgQuota
from app.modules.services.models import Service
from app.modules.telemetry import catalog
from app.modules.telemetry.adapters.base import BackendConfig
from app.modules.telemetry.adapters.loki import LokiAdapter, logql_string
from app.modules.telemetry.adapters.prometheus import PrometheusAdapter
from app.modules.telemetry.adapters.tempo import TempoAdapter, traceql_string
from app.modules.telemetry.schemas import (
    BackendStatus,
    LogEntry,
    LogQuery,
    LogResult,
    MetricQuery,
    MetricResult,
    Series,
    SeriesPoint,
    Span,
    TraceDetail,
    TraceQuery,
    TraceSearchResult,
    TraceSummary,
)

log = structlog.get_logger(__name__)
_ATTR_ALLOW = {
    "http_route",
    "http_status_code",
    "error_type",
    "dependency",
    "duration_ms",
    "event",
    "order_id",
    "fault",
    "previous_version",
    "new_version",
    "detected_level",
}


@dataclass
class Telemetry:
    """Per-request telemetry facade bound to one organisation."""

    org_id: uuid.UUID
    tenant: str
    tenant_label: str
    prometheus: PrometheusAdapter
    loki: LokiAdapter
    tempo: TempoAdapter
    max_range: timedelta
    max_log_lines: int
    max_traces: int

    async def aclose(self) -> None:
        for a in (self.prometheus, self.loki, self.tempo):
            await a.aclose()

    # --- bounds ------------------------------------------------------------------------------------
    def _bound(self, start: datetime, end: datetime, *, metrics: bool = False) -> tuple[datetime, datetime]:
        limit = self.max_range * (7 if metrics else 1)
        if end - start > limit:
            raise ValidationFailed(f"Time range exceeds the maximum of {limit}", code="range_too_large")
        return start, end

    async def _cached(self, kind: str, spec: dict[str, Any], fn: Any) -> Any:
        ttl = get_settings().telemetry_cache_seconds
        key = (
            "tc:"
            + hashlib.sha256(
                json.dumps([str(self.org_id), kind, spec], sort_keys=True, default=str).encode()
            ).hexdigest()
        )
        try:
            cached = await get_redis().get(key)
            if cached:
                return json.loads(cached)
        except Exception:
            cached = None
        result = await fn()
        try:
            await get_redis().set(key, json.dumps(result, default=str), ex=ttl)
        except Exception:  # noqa: S110
            pass
        return result

    # --- metrics -----------------------------------------------------------------------------------
    def promql(self, signal: str, services: list[str] | None, window_seconds: int = 60) -> str:
        return catalog.build(
            signal,
            tenant_label=self.tenant_label,
            tenant=self.tenant,
            services=services,
            window_seconds=window_seconds,
        )

    async def metric_range(self, q: MetricQuery) -> MetricResult:
        assert q.start and q.end
        start, end = self._bound(q.start, q.end, metrics=True)
        expr = self.promql(q.signal, q.services or None, q.window_seconds)

        async def run() -> dict[str, Any]:
            result, step = await self.prometheus.query_range(expr, start, end, q.step_seconds)
            return {"result": result, "step": step}

        data = await self._cached("metric_range", q.model_dump(mode="json"), run)
        sig = catalog.SIGNALS[q.signal]
        series = [
            Series(
                labels={k: v for k, v in r.get("metric", {}).items() if k != "__name__"},
                points=[SeriesPoint(t=float(t), v=_num(v)) for t, v in r.get("values", [])],
            )
            for r in data["result"]
        ]
        return MetricResult(
            signal=q.signal,
            unit=sig.unit,
            label=sig.label,
            query=expr,
            start=start,
            end=end,
            step_seconds=data["step"],
            series=series,
        )

    async def metric_instant(
        self, signal: str, services: list[str] | None, window_seconds: int = 60, at: datetime | None = None
    ) -> list[tuple[dict[str, str], float | None]]:
        expr = self.promql(signal, services, window_seconds)
        result = await self.prometheus.query(expr, at)
        return [
            (
                {k: v for k, v in r.get("metric", {}).items() if k != "__name__"},
                _num(r.get("value", [0, None])[1]),
            )
            for r in result
        ]

    async def versions(self) -> dict[str, str]:
        """Running version per service from ``sentinel_service_info`` (deployment correlation)."""
        sel = catalog.selector(self.tenant_label, self.tenant, None)
        result = await self.prometheus.query(f"max by (service, version) (sentinel_service_info{{{sel}}})")
        return {
            r["metric"].get("service", ""): r["metric"].get("version", "") for r in result if r.get("metric")
        }

    # --- logs --------------------------------------------------------------------------------------
    def logql(self, q: LogQuery) -> str:
        matchers = [f'sentinel_tenant="{self.tenant}"']
        if q.services:
            matchers.append(
                'service_name=~"' + "|".join(catalog.promql_regex_literal(s) for s in q.services) + '"'
            )
        else:
            matchers.append('service_name=~".+"')
        query = "{" + ", ".join(matchers) + "}"
        if q.text:
            query += f" |= {logql_string(q.text)}"
        if q.severities:
            query += ' | severity_text=~"' + "|".join(q.severities) + '"'
        if q.trace_id:
            query += f' | trace_id="{q.trace_id}"'
        if q.request_id:
            query += f" | request_id={logql_string(q.request_id)}"
        return query

    async def logs(self, q: LogQuery) -> LogResult:
        assert q.start and q.end
        start, end = self._bound(q.start, q.end)
        limit = min(q.limit, self.max_log_lines)
        query = self.logql(q)

        async def run() -> list[dict[str, Any]]:
            return await self.loki.query_range(query, start, end, limit, q.direction)

        streams = await self._cached("logs", {**q.model_dump(mode="json"), "limit": limit}, run)
        entries: list[LogEntry] = []
        for stream in streams:
            labels: dict[str, str] = stream.get("stream", {})
            for ts, line in stream.get("values", []):
                raw = line if isinstance(line, str) else str(line)
                entries.append(
                    LogEntry(
                        timestamp=datetime.fromtimestamp(int(ts) / 1e9, UTC),
                        service=labels.get("service_name", "unknown"),
                        severity=(
                            labels.get("severity_text") or labels.get("detected_level") or "INFO"
                        ).upper(),
                        message=redact_text(raw, 2000),
                        trace_id=labels.get("trace_id") or None,
                        span_id=labels.get("span_id") or None,
                        request_id=labels.get("request_id") or None,
                        attributes={
                            k: redact_text(str(v), 300) for k, v in labels.items() if k in _ATTR_ALLOW
                        },
                        suspicious=injection_scan(raw),
                    )
                )
        entries.sort(key=lambda e: e.timestamp, reverse=q.direction == "backward")
        return LogResult(query=query, entries=entries[:limit], truncated=len(entries) >= limit)

    # --- traces ------------------------------------------------------------------------------------
    def traceql(self, q: TraceQuery) -> str:
        parts = [f"resource.sentinel.tenant = {traceql_string(self.tenant)}"]
        if q.services:
            parts.append(
                "resource.service.name =~ "
                + traceql_string(
                    "|".join(catalog.promql_regex_literal(s).replace("\\\\", "\\") for s in q.services)
                )
            )
        if q.status == "error":
            parts.append("status = error")
        elif q.status == "ok":
            parts.append("status != error")
        if q.min_duration_ms:
            parts.append(f"duration > {int(q.min_duration_ms)}ms")
        if q.route:
            parts.append(f"span.http.route = {traceql_string(q.route)}")
        return "{ " + " && ".join(parts) + " }"

    async def search_traces(self, q: TraceQuery) -> TraceSearchResult:
        assert q.start and q.end
        start, end = self._bound(q.start, q.end)
        limit = min(q.limit, self.max_traces)
        traceql = self.traceql(q)

        async def run() -> list[dict[str, Any]]:
            return await self.tempo.search(traceql, start, end, limit)

        raw = await self._cached("traces", {**q.model_dump(mode="json"), "limit": limit}, run)
        traces = []
        for t in raw:
            try:
                start_ns = int(t.get("startTimeUnixNano", 0))
            except (TypeError, ValueError):
                start_ns = 0
            matched = sum(len(ss.get("spans", [])) for ss in (t.get("spanSets") or []))
            traces.append(
                TraceSummary(
                    trace_id=_norm_trace_id(t.get("traceID", "")),
                    root_service=t.get("rootServiceName") or "unknown",
                    root_name=t.get("rootTraceName") or "",
                    start=datetime.fromtimestamp(start_ns / 1e9, UTC),
                    duration_ms=float(t.get("durationMs") or 0),
                    error=True if q.status == "error" else None,
                    matched_spans=matched or None,
                )
            )
        return TraceSearchResult(query=traceql, traces=traces)

    async def trace(self, trace_id: str) -> TraceDetail:
        trace_id = trace_id.lower()
        if len(trace_id) != 32 or any(c not in "0123456789abcdef" for c in trace_id):
            raise ValidationFailed("trace_id must be 32 hex characters")

        async def run() -> Any:
            return await self.tempo.trace(trace_id)

        data = await self._cached("trace", {"id": trace_id}, run)
        if not data:
            raise NotFound("Trace not found (it may have expired from Tempo retention)")
        return parse_trace(trace_id, data, self.tenant)

    async def status(self) -> list[BackendStatus]:
        out = []
        for adapter in (self.prometheus, self.loki, self.tempo):
            cfg = adapter.cfg
            if not cfg.configured:
                out.append(
                    BackendStatus(
                        backend=cfg.kind,
                        url=None,
                        source="not_configured",
                        status="not_configured",
                        detail="No integration and no platform default",
                    )
                )
                continue
            try:
                latency = await adapter.ready()  # type: ignore[attr-defined]
                out.append(
                    BackendStatus(
                        backend=cfg.kind,
                        url=cfg.base_url,
                        source=cfg.source,
                        status="ok",  # type: ignore[arg-type]
                        latency_ms=round(latency, 1),
                    )
                )
            except UpstreamUnavailable as exc:
                out.append(
                    BackendStatus(
                        backend=cfg.kind,
                        url=cfg.base_url,
                        source=cfg.source,
                        status="error",  # type: ignore[arg-type]
                        detail=exc.message,
                    )
                )
        return out


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):  # NaN / Inf
        return None
    return f


def _norm_id(value: Any, length: int) -> str:
    if not value:
        return ""
    s = str(value)
    if len(s) == length and all(c in "0123456789abcdefABCDEF" for c in s):
        return s.lower()
    try:
        return base64.b64decode(s).hex().rjust(length, "0")[-length:]
    except (binascii.Error, ValueError):
        return s.lower()


def _norm_trace_id(value: Any) -> str:
    s = str(value or "")
    return s.lower().rjust(32, "0") if all(c in "0123456789abcdefABCDEF" for c in s) else _norm_id(s, 32)


def _attr_value(v: dict[str, Any]) -> Any:
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in v:
            val = v[key]
            return int(val) if key == "intValue" else val
    if "arrayValue" in v:
        return [_attr_value(x) for x in v["arrayValue"].get("values", [])]
    return None


def _attrs(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {a.get("key", ""): _attr_value(a.get("value", {})) for a in items or []}


_KIND = {"1": "internal", "2": "server", "3": "client", "4": "producer", "5": "consumer"}


def _kind(v: Any) -> str:
    s = str(v or "")
    if s in _KIND:
        return _KIND[s]
    return s.replace("SPAN_KIND_", "").lower() or "internal"


def _status(v: dict[str, Any] | None) -> str:
    code = str((v or {}).get("code", ""))
    if code in ("2", "STATUS_CODE_ERROR"):
        return "error"
    if code in ("1", "STATUS_CODE_OK"):
        return "ok"
    return "unset"


def parse_trace(trace_id: str, data: dict[str, Any], tenant: str) -> TraceDetail:
    batches = (
        data.get("batches")
        or data.get("resourceSpans")
        or (data.get("trace") or {}).get("resourceSpans")
        or []
    )
    spans: list[Span] = []
    for batch in batches:
        res = _attrs((batch.get("resource") or {}).get("attributes"))
        if res.get("sentinel.tenant") != tenant:
            # Never return spans that belong to another tenant, even if the trace ID was guessed.
            continue
        service = str(res.get("service.name", "unknown"))
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for s in scope.get("spans", []):
                start = int(s.get("startTimeUnixNano", 0))
                end = int(s.get("endTimeUnixNano", start))
                attrs = redact_value(_attrs(s.get("attributes")), max_len=500)
                status = s.get("status") or {}
                spans.append(
                    Span(
                        span_id=_norm_id(s.get("spanId"), 16),
                        parent_span_id=_norm_id(s.get("parentSpanId"), 16) or None,
                        service=service,
                        name=s.get("name", ""),
                        kind=_kind(s.get("kind")),
                        start=datetime.fromtimestamp(start / 1e9, UTC),
                        end=datetime.fromtimestamp(end / 1e9, UTC),
                        duration_ms=round((end - start) / 1e6, 3),
                        status=_status(status),  # type: ignore[arg-type]
                        status_message=redact_text(status.get("message"), 300) or None,
                        attributes=attrs,
                        events=[
                            {
                                "name": e.get("name"),
                                "attributes": redact_value(_attrs(e.get("attributes")), max_len=500),
                            }
                            for e in s.get("events", [])
                        ][:10],
                        peer_service=attrs.get("peer.service"),
                    )
                )
    if not spans:
        raise NotFound("Trace not found")
    by_id = {s.span_id: s for s in spans}
    for s in spans:  # depth via parent chain
        depth, cur, seen = 0, s, set()
        while cur.parent_span_id and cur.parent_span_id in by_id and cur.span_id not in seen:
            seen.add(cur.span_id)
            cur = by_id[cur.parent_span_id]
            depth += 1
        s.depth = depth
    spans.sort(key=lambda s: (s.start, s.depth))
    t_start = min(s.start for s in spans)
    t_end = max(s.end for s in spans)
    errors = [s for s in spans if s.status == "error"]
    # Culprit: the deepest error span none of whose children errored (where the failure originated).
    error_parents = {s.parent_span_id for s in errors if s.parent_span_id}
    leaves = [s for s in errors if s.span_id not in error_parents]
    culprit = max(leaves, key=lambda s: (s.depth, s.duration_ms)).span_id if leaves else None
    return TraceDetail(
        trace_id=trace_id,
        spans=spans,
        services=sorted({s.service for s in spans}),
        start=t_start,
        duration_ms=round((t_end - t_start).total_seconds() * 1000, 3),
        error_spans=len(errors),
        culprit_span_id=culprit,
    )


# --- resolution -------------------------------------------------------------------------------------------
def _backend_from_integration(kind: str, integ: Integration | None) -> BackendConfig:
    s = get_settings()
    if integ is not None and integ.enabled and integ.config.get("base_url"):
        cfg = integ.config
        headers: dict[str, str] = {}
        auth = None
        secret = decrypt_secret(integ.secret_encrypted)
        if cfg.get("auth_type") == "bearer" and secret:
            headers["Authorization"] = f"Bearer {secret}"
        elif cfg.get("auth_type") == "basic" and secret:
            auth = (str(cfg.get("username", "")), secret)
        if cfg.get("tenant_header"):  # e.g. Loki/Tempo multi-tenancy X-Scope-OrgID
            headers["X-Scope-OrgID"] = str(cfg["tenant_header"])
        return BackendConfig(kind, str(cfg["base_url"]).rstrip("/"), "integration", headers, auth)
    default = {"prometheus": s.prometheus_url, "loki": s.loki_url, "tempo": s.tempo_url}[kind]
    if s.allow_platform_defaults and default:
        return BackendConfig(kind, default.rstrip("/"), "platform_default")
    return BackendConfig(kind, None, "not_configured")


async def for_org(db: AsyncSession, org: Organization) -> Telemetry:
    rows = (
        (
            await db.execute(
                select(Integration).where(
                    Integration.org_id == org.id, Integration.kind.in_(["prometheus", "loki", "tempo"])
                )
            )
        )
        .scalars()
        .all()
    )
    by_kind = {i.kind: i for i in rows}
    quota = await db.get(OrgQuota, org.id)
    prom_integ = by_kind.get("prometheus")
    tenant_label = str((prom_integ.config if prom_integ else {}).get("tenant_label", "sentinel_tenant"))
    return Telemetry(
        org_id=org.id,
        tenant=org.telemetry_tenant,
        tenant_label=tenant_label,
        prometheus=PrometheusAdapter(_backend_from_integration("prometheus", prom_integ)),
        loki=LokiAdapter(_backend_from_integration("loki", by_kind.get("loki"))),
        tempo=TempoAdapter(_backend_from_integration("tempo", by_kind.get("tempo"))),
        max_range=timedelta(hours=quota.telemetry_max_range_hours if quota else 24),
        max_log_lines=quota.telemetry_max_log_lines if quota else 500,
        max_traces=quota.telemetry_max_traces if quota else 50,
    )


async def registered_service_names(db: AsyncSession, org_id: uuid.UUID) -> set[str]:
    return set((await db.execute(select(Service.name).where(Service.org_id == org_id))).scalars())


async def check_services(db: AsyncSession, org_id: uuid.UUID, names: list[str]) -> list[str]:
    """Only services registered in the org may be queried."""
    if not names:
        return names
    known = await registered_service_names(db, org_id)
    unknown = sorted(set(names) - known)
    if unknown:
        raise ValidationFailed("Unknown services for this organization", details={"services": unknown})
    return names
