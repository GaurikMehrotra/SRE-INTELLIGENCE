# SENTINEL — System Architecture

## 1. Context

```mermaid
flowchart LR
  subgraph Users
    OP[Operator / Engineer]
    ADM[Owner / Admin]
  end
  subgraph SENTINEL
    UI[Next.js operator UI]
    API[FastAPI modular monolith]
    WRK[Celery workers<br/>detection · correlation · ai · maintenance · evaluation]
    BEAT[Celery beat scheduler]
    PG[(PostgreSQL 16<br/>RLS tenant isolation)]
    RD[(Redis<br/>broker · cache · rate limits)]
  end
  subgraph Observability
    COL[OpenTelemetry Collector]
    PROM[Prometheus]
    LOKI[Loki]
    TEMPO[Tempo]
    AM[Alertmanager]
    GRAF[Grafana]
  end
  subgraph Demo["Demo environment (sandbox)"]
    GW[api-gateway] --> USR[user-service]
    GW --> ORD[order-service]
    ORD --> INV[inventory-service]
    ORD --> PAY[payment-service]
    ORD -. queue .-> NOT[notification-service]
    PAY --> EXT[partner-api simulator]
    NOT --> EXT
    USR & ORD & INV & PAY --> DDB[(demo-db)]
    LG[loadgen] --> GW
    CH[chaos-controller] -. faults .-> GW & USR & ORD & INV & PAY & NOT & EXT
  end
  LLM[[LLM provider<br/>Anthropic · OpenAI-compatible · local]]

  OP & ADM --> UI --> API
  API --> PG & RD
  WRK --> PG & RD
  BEAT --> RD
  API & WRK --> PROM & LOKI & TEMPO
  WRK --> LLM
  API -- sandbox remediation / diagnostics --> CH
  Demo -- OTLP traces+logs --> COL --> TEMPO & LOKI
  PROM -- scrape /metrics --> Demo
  PROM --> AM -- webhook --> API
  GRAF --> PROM & LOKI & TEMPO
  CH -- deployment webhook --> API
```

## 2. Architectural style

SENTINEL is a **modular monolith**: one FastAPI application and one Celery worker codebase sharing a domain
layer, deployed as separately scalable processes (API, workers per queue, beat). Telemetry infrastructure and
the demo environment are independently deployable containers. This avoids premature microservices while keeping
module boundaries explicit enough to extract a module later (e.g. ingestion) if load requires.

### Backend module boundaries (`backend/app/modules/*`)

| Module | Owns | Depends on |
|---|---|---|
| `auth` | users, sessions, verification/reset tokens, password hashing, login throttling | core |
| `orgs` | organisations, memberships, invitations, teams, settings, quotas, retention policies | auth |
| `audit` | append-only audit events, audit search | core |
| `services` | service registry, dependencies, dependency history, health snapshots, blast radius | telemetry |
| `telemetry` | Prometheus/Loki/Tempo adapters, metric catalogue, structured query specs, redaction | integrations |
| `deployments` | deployment/change events and webhooks | services |
| `alerts` | alert rules, rule states, detection engine, ingestion, dedup, grouping, severity | telemetry, services, incidents |
| `incidents` | incident lifecycle, state machine, timeline, notes, evidence, related incidents | services |
| `correlation` | evidence collection, correlation, ranking, gaps, contradictions, candidate causes | telemetry, incidents, deployments, alerts |
| `ai` | provider adapters, prompt building, output validation, budgets, usage | correlation, incidents, runbooks |
| `actions` | action catalogue, validation, approval workflow, execution (read-only/simulate/sandbox) | telemetry, services, incidents |
| `postmortems` | postmortems, reviews, follow-up tasks, export | incidents, ai |
| `runbooks` | versioned runbooks, search, permission-aware retrieval | services |
| `evaluation` | scenario dataset, runner, metrics, history, comparison | alerts, incidents, correlation, ai, actions |
| `admin` | API keys, integrations, feature flags, usage, export, deletion | orgs, audit |
| `notifications` | in-app notifications | orgs |

Each module has `models.py` (SQLAlchemy), `schemas.py` (Pydantic v2), `service.py` (domain logic, no HTTP),
`router.py` (FastAPI routes, thin). Cross-module calls go through `service.py` functions, never through another
module's router.

`backend/app/core` provides configuration, database/session management, tenancy context, RBAC, security
primitives, rate limiting, structured logging, OpenTelemetry self-instrumentation, error model, pagination and
HTTP client utilities.

## 3. Request flow and tenancy

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Next.js (rewrite /api → backend)
  participant A as FastAPI
  participant D as PostgreSQL
  B->>N: GET /api/v1/orgs/{org_id}/incidents (cookie)
  N->>A: proxied request
  A->>A: RequestContext middleware (request_id, logging, metrics)
  A->>A: authenticate (access JWT cookie or API key)
  A->>D: load membership(org_id, user) → role
  A->>A: require_permission("incidents:read")
  A->>D: BEGIN; set_config('app.org_id', org_id, true)
  A->>D: SELECT … WHERE org_id = :org_id (+ RLS policy)
  A-->>B: JSON page {items,total,limit,offset}
```

Tenant isolation is enforced three times: (1) the path-scoped dependency verifies membership/API-key binding,
(2) repository helpers always filter by `org_id` and return 404 for foreign IDs, (3) PostgreSQL row-level
security on every tenant table rejects rows whose `org_id` differs from the transaction's `app.org_id`. Workers
operating across tenants set `app.bypass_rls` explicitly and are the only code path that does.

## 4. Detection and investigation pipeline

```mermaid
flowchart LR
  BEAT[beat: every 30s] --> DET[detection.evaluate_org]
  DET -->|PromQL from metric catalogue| PROM[(Prometheus)]
  DET --> RS[rule state machine<br/>ok → pending → firing]
  RS --> ING[alert ingestion]
  AMW[Alertmanager / webhook] --> ING
  ING --> DEDUP[fingerprint dedup] --> GRP[grouping] --> SEV[severity classifier] --> INC[incident create/attach]
  INC --> COR[correlation run]
  COR --> P2[(Prometheus)] & L2[(Loki)] & T2[(Tempo)] & DB[(deployments, alerts, deps)]
  COR --> EV[evidence items + timeline + gaps + contradictions + candidate causes]
  EV --> AI[AI assistant<br/>optional]
  AI --> VAL[Pydantic + evidence-ref validation] --> UI[workspace]
```

## 5. Frontend architecture (`frontend/`)

- Next.js App Router, TypeScript strict, Tailwind CSS, shadcn/ui-style components (Radix primitives),
  TanStack Query for server state, Recharts for time series, React Flow (`@xyflow/react`) for topology,
  `next-themes` for light/dark.
- Routes: `(auth)/login|register|forgot-password|reset-password|verify-email|accept-invite`,
  `/orgs/new`, and org-scoped `/[org]/…` (overview, services, topology, incidents, incidents/[number],
  alerts, alert-rules, metrics, logs, traces, traces/[traceId], postmortems, runbooks, evaluation,
  settings/*, audit, usage, profile).
- `lib/api.ts` — typed fetch client with CSRF header, 401 → refresh → retry, error normalisation.
- `lib/hooks/*` — one hook module per backend module. No fake data: every widget renders a backend response
  and has loading, empty and error states.
- Next.js rewrites `/api/*` to the backend, giving same-origin cookies without CORS in the browser.

## 6. Data stores

| Store | Data | Notes |
|---|---|---|
| PostgreSQL | All product data | RLS, tenant-leading composite indexes, Alembic migrations |
| Redis db 0 | Celery broker/results | |
| Redis db 1 | Rate limits, caches (telemetry responses ≤ 15 s), locks | Keys prefixed by org |
| Prometheus | Metrics (demo services, SENTINEL itself) | Retention `--storage.tsdb.retention.time` |
| Loki | Logs via OTLP | `retention_period`, compactor deletion |
| Tempo | Traces via OTLP | `block_retention` |

## 7. Background processing

Celery 5 with Redis broker. Queues are isolated so a slow LLM call cannot starve detection:

| Queue | Tasks | Default concurrency |
|---|---|---|
| `detection` | `evaluate_all_orgs`, `evaluate_org`, `resolve_stale_alerts` | 2 |
| `correlation` | `run_correlation`, `discover_dependencies`, `snapshot_service_health` | 2 |
| `ai` | `run_ai_analysis`, `draft_postmortem` | 2 |
| `actions` | `execute_action` | 2 |
| `maintenance` | retention purge, org deletion purge, data export, integration health checks, emails | 1 |
| `evaluation` | `run_evaluation` | 1 |

Tasks are idempotent where possible (keyed by incident/run IDs), use `acks_late`, bounded retries with
exponential backoff, and hard/soft time limits.

## 8. Scalability

- API and workers are stateless; scale horizontally behind a load balancer.
- Every tenant table has `org_id` as the leading column of its query indexes.
- Telemetry queries are bounded (max range, max results, step clamping) per org quota and cached briefly.
- Detection fans out per org (`evaluate_org` tasks) with a per-org Redis lock to prevent overlapping runs.
- SQLAlchemy async pool (`pool_size`, `max_overflow`, `pool_pre_ping`, `pool_recycle`) configurable; RDS
  Proxy/PgBouncer recommended beyond a few API replicas.
- Large tables (audit_events, alerts, incident_events, ai_requests, service_health_snapshots) are purged by
  retention jobs; partitioning by month is the documented next step.

## 9. Deployment architecture

- **Local / demo:** `docker compose up` runs everything including the demo environment.
- **AWS (Terraform, `infra/terraform`):** VPC (2 AZ, public + private subnets, *no NAT gateway by default*, VPC
  endpoints for ECR/S3/Logs/Secrets Manager), ECS Fargate services (api, worker, beat, frontend, optional demo
  stack), ALB with HTTPS, RDS PostgreSQL 16, ElastiCache Redis, S3 (exports, with lifecycle rules), Secrets
  Manager, CloudWatch logs, AWS Budgets alarm. Designed for *provision → demo → destroy*. See
  `docs/deployment/AWS.md`.
- **Low-cost public demo:** frontend on static/Vercel-style hosting, API + worker on a small container host,
  managed Postgres. See `docs/deployment/DEPLOYMENT.md`.

## 10. Key trade-offs

| Decision | Alternative | Why |
|---|---|---|
| Modular monolith + Celery | Microservices | Small team, shared domain; process-level scaling suffices |
| Structured telemetry queries only | Raw PromQL/LogQL from users | Enforces tenant label scoping and bounded cost; raw queries can bypass both |
| Prometheus scrape for demo metrics, OTLP for traces/logs | All-OTLP metrics | Exact, stable metric names for the detection catalogue; OTel still owns traces/logs |
| RLS in addition to app filters | App filters only | Defence in depth against a forgotten `WHERE org_id` |
| Deterministic detection/correlation before AI | AI-first triage | Reproducible, testable, explainable; AI cannot invent signals |
| Simulated/sandbox remediation | Real remediation | Safety boundary of v1 by design |
