# SENTINEL — Deterministic Domain Rules

Detection, severity, grouping, incident state transitions and authorisation are deterministic Python
(`backend/app/modules/alerts/engine.py`, `severity.py`, `incidents/state_machine.py`, `core/rbac.py`).
No AI is involved in any of these decisions.

## 1. Signals and metric catalogue

Signals are compiled to PromQL from `app/modules/telemetry/catalog.py`. `{sel}` is replaced by the tenant
selector plus the service matcher (`sentinel_tenant="demo",service="order-service"`); `{w}` by the rule window.

| Signal | Unit | PromQL template |
|---|---|---|
| `request_rate` | req/s | `sum by (service) (rate(sentinel_http_requests_total{sel}[w]))` |
| `error_rate` | ratio | `sum by (service) (rate(sentinel_http_requests_total{sel,status_class="5xx"}[w])) / clamp_min(sum by (service) (rate(sentinel_http_requests_total{sel}[w])), 1e-9)` |
| `availability` | ratio | `1 - error_rate` (computed from the same series) |
| `latency_p50/p95/p99` | seconds | `histogram_quantile(q, sum by (service, le) (rate(sentinel_http_request_duration_seconds_bucket{sel}[w])))` |
| `cpu_usage` | ratio of 1 core | `max by (service) (rate(process_cpu_seconds_total{sel}[w]))` |
| `memory_usage` | bytes | `max by (service) (process_resident_memory_bytes{sel})` |
| `memory_utilization` | ratio | `max by (service) (process_resident_memory_bytes{sel} / sentinel_memory_limit_bytes{sel})` |
| `db_connections_in_use` | count | `max by (service) (sentinel_db_pool_connections{sel,state="in_use"})` |
| `db_connections_saturation` | ratio | in_use / max of the pool |
| `dependency_error_rate` | ratio | `sum by (service, target) (rate(sentinel_dependency_requests_total{sel,outcome="error"}[w])) / clamp_min(sum by (service, target) (rate(sentinel_dependency_requests_total{sel}[w])), 1e-9)` |
| `dependency_latency_p95` | seconds | `histogram_quantile(0.95, sum by (service, target, le) (rate(sentinel_dependency_duration_seconds_bucket{sel}[w])))` |
| `queue_depth` | messages | `max by (service) (sentinel_queue_depth{sel})` |
| `request_rate_drop` | ratio | current rate / rate 30 m ago (`offset 30m`) |

## 2. Alert rule evaluation

For every enabled rule and every matching service (rule `service_id` or all services of kind `application`):

```
value = query(signal)
breach = compare(value, comparator, threshold)        # gt / lt / gte / lte
state ok      + breach  → pending (pending_since = now)  ; or firing if for_seconds == 0
state pending + breach  → firing when now - pending_since ≥ for_seconds
state pending + !breach → ok
state firing  + breach  → firing (alert.last_seen_at = now, occurrence_count += 1)
state firing  + !breach → ok after `resolve_after_evaluations` consecutive clear evaluations (default 2) → alert resolved
no data                 → state unchanged, `no_data` counter; after 3 consecutive no-data evaluations a
                          `telemetry_missing` alert (SEV-4) is raised for the service if the rule has `alert_on_no_data`
```

## 3. Fingerprints and deduplication

`fingerprint = sha256(org_id | source | rule_id or alertname | service | sorted(identifying labels))[:32]`.
A partial unique index allows one non-resolved alert per fingerprint. A repeated firing (rule re-evaluation,
Alertmanager re-send, duplicate webhook) updates `last_seen_at`, `value` and increments `occurrence_count`;
no new alert or incident is created.

## 4. Severity classification

```
base = rule.severity  |  label map: critical→SEV-1, high/error→SEV-2, warning/medium→SEV-3, info/low→SEV-4
bump = 0
if service.tier == 1 and signal in {error_rate, availability, latency_p95, latency_p99}: bump += 1
if magnitude ≥ 3.0 (value/threshold for gt, threshold/value for lt):                   bump += 1
if blast_radius.impacted_services ≥ 3:                                                  bump += 1
severity = max(SEV-1, base - min(bump, 2))      # lower number = more severe
```

Incident severity = most severe of its alerts at attach time. Automatic changes only *escalate*; humans with
`incidents:command` may change severity either way (recorded with a reason).

## 5. Grouping and incident creation

When a new (non-duplicate) alert fires:

1. Find open incidents (status ∉ {resolved, closed}) in the org whose affected services include the alert's
   service **or** a direct upstream/downstream neighbour of it, with activity within `grouping_window_minutes`
   (default 15). If several match, pick the most recently active. Attach the alert (`incident_id`), add the
   service as `impacted`, append `alert_linked` to the timeline, re-evaluate severity.
2. Otherwise, if `rule.auto_create_incident` (or the webhook alert's `sentinel_auto_incident` label) and the
   alert severity is at least `incident_policy.auto_create_min_severity` (default SEV-3) → create an incident:
   title from the alert, `started_at` = alert `starts_at` (earliest evidence), `detected_at` = now, status
   `triggered`, affected service as `primary`, owner = service team's on-call default (none in v1 → unassigned),
   and enqueue a correlation run.
3. Otherwise the alert stays standalone (`group_key = svc:<service>`).

## 6. Incident state machine

```mermaid
stateDiagram-v2
  [*] --> triggered
  triggered --> acknowledged
  triggered --> investigating
  acknowledged --> investigating
  investigating --> identified
  investigating --> monitoring
  identified --> investigating
  identified --> monitoring
  monitoring --> investigating
  monitoring --> identified
  triggered --> resolved
  acknowledged --> resolved
  investigating --> resolved
  identified --> resolved
  monitoring --> resolved
  resolved --> investigating: reopen (incidents:command)
  resolved --> closed: incidents:command
  closed --> [*]
```

| Transition | Side effects / requirements |
|---|---|
| → acknowledged | `acknowledged_at`, owner = actor if unassigned |
| → identified | sets `identified_at`; recommended to record a finding |
| → monitoring | `mitigated_at` |
| → resolved | requires `resolution_summary`; `resolved_at`; linked firing alerts are *not* auto-resolved (they resolve when telemetry clears) |
| resolved → investigating | reopen; clears `resolved_at`; reason required |
| → closed | `closed_at`; SEV-1/2 require a postmortem in `approved`/`published` unless the org policy disables the requirement |

## 7. Escalation

A beat task checks open incidents: if `status = triggered` for longer than `ack_timeout_minutes` (default 15)
the incident's `escalation_level` is incremented, an `escalation` timeline event is written and in-app
notifications are sent to Incident Commanders and Admins. Manual escalation is available to `incidents:command`.

## 8. Blast radius

Given service S and active dependency edges (caller → callee):

- **Upstream impact** (who is affected if S fails): reverse BFS from S over caller edges.
- **Downstream suspects** (what S depends on): forward BFS from S.
- Each impacted service gets `depth` and `path`; `impact_score = Σ (1/depth) × tier_weight` with tier weights
  {1: 4, 2: 3, 3: 2, 4: 1}. Results are labelled *estimated* — derived from observed call graphs, not proven
  failure propagation.
