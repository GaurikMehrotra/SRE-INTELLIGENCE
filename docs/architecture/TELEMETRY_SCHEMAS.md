# SENTINEL — Telemetry and Event Schemas

## 1. Demo service telemetry contract

### Resource attributes (traces + logs, OTLP)

| Attribute | Example | Notes |
|---|---|---|
| `service.name` | `order-service` | Matches `services.name` in the registry |
| `service.version` | `1.4.2` | Changes on (simulated) deployments |
| `deployment.environment` | `demo` | |
| `sentinel.tenant` | `demo` | Tenant selector; indexed as Loki label `sentinel_tenant`, queried in Tempo as `resource.sentinel.tenant` |

### Metrics (Prometheus scrape of each service's `/metrics`)

`service` and `sentinel_tenant` labels are attached by the Prometheus scrape configuration (target labels), so
the same labels exist on application *and* process metrics.

| Metric | Type | Labels |
|---|---|---|
| `sentinel_http_requests_total` | counter | `route`, `method`, `status_code`, `status_class` (`2xx`…`5xx`) |
| `sentinel_http_request_duration_seconds` | histogram | `route`, `method` |
| `sentinel_dependency_requests_total` | counter | `target`, `outcome` (`success`, `error`, `timeout`) |
| `sentinel_dependency_duration_seconds` | histogram | `target` |
| `sentinel_db_pool_connections` | gauge | `state` (`in_use`, `idle`, `max`) |
| `sentinel_queue_depth` | gauge | `queue` |
| `sentinel_memory_limit_bytes` | gauge | — |
| `sentinel_service_info` | gauge (=1) | `version` |
| `process_cpu_seconds_total`, `process_resident_memory_bytes` | standard | — |

### Logs (OTLP → Loki; also JSON on stdout)

| Field | Where in Loki | Example |
|---|---|---|
| body | line | `payment authorization failed: upstream returned 503` |
| `severity_text` | structured metadata | `ERROR` |
| `trace_id`, `span_id` | structured metadata | 32/16 hex |
| `request_id` | structured metadata | `req_7f3a…` |
| `http_route`, `http_status_code`, `error_type`, `dependency`, `duration_ms`, `event` | structured metadata | |

stdout JSON line: `{"ts","level","service","version","message","trace_id","span_id","request_id",…}`.

### Traces (OTLP → Tempo)

| Span | Kind | Key attributes |
|---|---|---|
| inbound HTTP | SERVER | `http.method`, `http.route`, `http.status_code`, `request_id` |
| outbound HTTP to another service | CLIENT | `peer.service`, `http.method`, `http.url`, `http.status_code`, `sentinel.dependency.kind=http` |
| database query | CLIENT | `peer.service=demo-db`, `db.system=postgresql`, `db.operation`, `db.statement` (parameterised) |
| external API | CLIENT | `peer.service=partner-api`, `sentinel.dependency.kind=external` |
| queue publish/consume | PRODUCER/CONSUMER | `messaging.system=redis`, `messaging.destination.name` |

Errors set span status `ERROR` and record an exception event. W3C `traceparent` propagation is used between
services; the queue carries `traceparent` in the message.

## 2. Inbound event schemas

### Deployment webhook — `POST /api/v1/webhooks/deployments/{integration_id}`

Header `Authorization: Bearer <integration webhook token>`.

```json
{
  "service": "payment-service",
  "version": "2.3.0",
  "previous_version": "2.2.9",
  "environment": "demo",
  "status": "succeeded",
  "deployed_by": "ci@github-actions",
  "commit_sha": "4f1c2e9",
  "change_summary": "Switch partner API client to new timeout config",
  "started_at": "2026-12-09T10:00:00Z",
  "finished_at": "2026-12-09T10:01:10Z",
  "external_id": "gha-run-123456"
}
```

`external_id` makes the webhook idempotent per org.

### Generic alert webhook — `POST /api/v1/webhooks/alerts/{integration_id}`

```json
{
  "alerts": [{
    "title": "Checkout latency high",
    "description": "p95 above 1.5s",
    "service": "order-service",
    "severity": "high",
    "status": "firing",
    "labels": {"team": "payments"},
    "annotations": {"runbook": "…"},
    "starts_at": "2026-12-09T10:02:00Z",
    "ends_at": null,
    "fingerprint": "optional-upstream-fingerprint"
  }]
}
```

### Alertmanager webhook — `POST /api/v1/webhooks/alertmanager/{integration_id}`

Standard Alertmanager v4 payload. Mapping: `labels.alertname` → title, `labels.service` → service,
`labels.severity` → severity map, `annotations.summary/description` → description, `status`,
`startsAt/endsAt`, `fingerprint`.

## 3. Structured telemetry query specs (`app/modules/telemetry/schemas.py`)

All explorers, diagnostics, AI-suggested queries and the correlation engine use these specs.

```jsonc
// MetricQuery
{"signal": "error_rate", "services": ["order-service"], "start": "…", "end": "…",
 "step_seconds": 30, "window_seconds": 60, "target": null}
// LogQuery
{"services": ["payment-service"], "start": "…", "end": "…", "severities": ["ERROR","WARN"],
 "text": "timeout", "trace_id": null, "request_id": null, "limit": 200, "direction": "backward"}
// TraceQuery
{"services": ["order-service"], "start": "…", "end": "…", "status": "error",
 "min_duration_ms": 500, "route": null, "limit": 20}
```

Bounds (defaults, overridable per org quota): max range 24 h for logs/traces and 7 d for metrics, max 500 log
lines, max 50 traces, max 11 000 points per series (step is clamped upward), max 10 services per query,
free-text ≤ 200 characters (escaped, never interpreted as LogQL).

## 4. Internal domain events (timeline `incident_events.kind`)

`created`, `status_changed`, `severity_changed`, `assigned`, `commander_changed`, `escalated`, `note_added`,
`finding_recorded`, `handover`, `alert_linked`, `alert_resolved`, `service_added`, `evidence_added`,
`evidence_pinned`, `correlation_completed`, `deployment_correlated`, `telemetry_anomaly`, `ai_analysis`,
`action_proposed`, `action_approved`, `action_rejected`, `action_executed`, `runbook_linked`,
`postmortem_created`, `postmortem_approved`, `related_incident_linked`.

Each event: `{id, incident_id, occurred_at, recorded_at, kind, actor_type, actor_id, actor_label, summary, data}`.

## 5. Evidence item schema

```json
{
  "ref": "EV-7", "kind": "trace", "source": "tempo",
  "title": "Error trace: POST /orders → payment-service → partner-api 503",
  "summary": "12 of 20 sampled error traces end at partner-api (HTTP 503) under payment-service",
  "service": "payment-service", "occurred_at": "…", "window_start": "…", "window_end": "…",
  "query": {"backend": "tempo", "traceql": "{…}", "range": ["…", "…"]},
  "data": {"trace_ids": ["…"], "culprit_span": {"service": "payment-service", "peer": "partner-api", "status": 503}},
  "score": 0.91, "anomaly": {"baseline": 0.002, "current": 0.61, "ratio": 305.0},
  "flags": ["suspicious_content?"], "collected_at": "…"
}
```
