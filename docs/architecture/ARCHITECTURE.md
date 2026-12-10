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

- Next.js 15 App Router (standalone output), React 19, TypeScript strict, Tailwind CSS v4 with CSS-variable
  themes (`next-themes`, light/dark), Radix primitives (dialog, dropdown, tabs, switch), TanStack Query 5,
  Recharts, React Flow (`@xyflow/react` + dagre) for topology, `react-markdown` for runbooks and postmortems.
- **API contract:** `src/lib/api/schema.d.ts` is generated from the backend's OpenAPI document
  (`frontend/openapi.json`). `src/lib/api/client.ts` wraps `openapi-fetch`: it adds the CSRF header on unsafe
  methods, retries once through `/auth/refresh` on a 401, and normalises errors into `ApiError` (code, message,
  request id). CI fails on any drift between backend and frontend schemas.
- **Same-origin proxy:** the route handler `src/app/api/[...path]/route.ts` forwards `/api/*` to `BACKEND_URL`.
  It reads the value at request time, so one image works in every environment. It preserves cookies
  (multiple `Set-Cookie`) and the forwarding headers.
- **Routes:**
  - auth: `/login`, `/register`, `/forgot-password`, `/reset-password`, `/verify-email`, `/accept-invite`;
  - `/onboarding` (first organisation) and `/account` (profile, password, sessions);
  - org-scoped under `/o/[orgId]/…`: overview, services, services/[id], topology, incidents,
    incidents/[id], alerts, alert-rules, actions, actions/[id], assistant, metrics, logs, traces,
    traces/[traceId], postmortems, postmortems/[id], follow-ups, runbooks, runbooks/[id], evaluation,
    evaluation/[runId], evaluation/compare, settings, members, integrations, usage, audit.
- **Authorisation in the UI:** the org layout checks membership via `/auth/me`. Navigation entries and controls
  are hidden or disabled with the same permission strings the backend enforces (`src/lib/permissions.ts`).
  The backend remains the authority.
- **State:** server state lives only in TanStack Query. Filters, tabs and ranges live in the URL, so views can be
  shared. Every view has loading, empty and error states and renders only backend data.
- **Tests:** Playwright specs in `frontend/e2e` (see `docs/development/TESTING.md`).

## 6. Data stores

| Store | Data | Notes |
|---|---|---|
| PostgreSQL | All product data | RLS, tenant-leading composite indexes, Alembic migrations |
| Redis db 0 | Celery broker/results | |
| Redis db 1 | Rate limits, caches (telemetry responses, `SENTINEL_TELEMETRY_CACHE_SECONDS`), locks | Keys prefixed by org |
| Prometheus | Metrics (demo services, SENTINEL itself) | Retention `--storage.tsdb.retention.time` |
| Loki | Logs via OTLP | `retention_period`, compactor deletion |
| Tempo | Traces via OTLP | `block_retention` |

## 7. Background processing

Celery 5 with a Redis broker. Queues are isolated, so a slow LLM call cannot starve detection. Routing is by task
name prefix (`app/workers/celery_app.py`):

| Queue | Tasks | Consumer (Compose) |
|---|---|---|
| `detection` | `sentinel.detection.evaluate_rules` (beat), `check_escalations` (beat), `refresh_health` (beat) | `worker-core` |
| `correlation` | `sentinel.correlation.run`, `discover_dependencies` (beat) | `worker-core` |
| `actions` | `sentinel.actions.execute` | `worker-core` |
| `ai` | `sentinel.ai.run_analysis`: incident analyses (summary, hypotheses, diagnostics, handover, timeline, gaps, chat) and postmortem drafts | `worker-ai` |
| `maintenance` | `purge_retention` (beat, nightly), `purge_deleted_orgs` (beat, nightly), `build_export`, `send_email` | `worker-maintenance` |
| `evaluation` | `sentinel.evaluation.run` | `worker-maintenance` |

Global settings are `task_acks_late`, `task_reject_on_worker_lost` and `worker_prefetch_multiplier=1`.

- Long tasks have soft and hard time limits.
- Periodic tasks set `expires`, so a backlog does not pile up.
- `actions.execute` is deliberately *not* acks-late, so a crash never re-runs a remediation.
- Rule evaluation takes a per-organisation Redis lock (`lock:detect:{org}`), so runs cannot overlap.

## 8. Scalability

- API and workers are stateless; scale horizontally behind a load balancer.
- Every tenant table has `org_id` as the leading column of its query indexes.
- Telemetry queries are bounded (max range, max results, step clamping) per org quota and cached briefly.
- Detection evaluates each organisation under a per-org Redis lock to prevent overlapping runs.
- SQLAlchemy async pool (`pool_size`, `max_overflow`, `pool_pre_ping`, `pool_recycle`) configurable; RDS
  Proxy/PgBouncer recommended beyond a few API replicas.
- Large tables (audit_events, alerts, incident_events, ai_requests, service_health_snapshots) are purged by
  retention jobs; partitioning by month is the documented next step.

## 9. Deployment architecture

- **Local / demo:** `docker compose up --build` runs everything: the app, the observability stack and the demo
  shop with fault injection and load.
- **Production (implemented):** a single host running `docker-compose.yml` plus `docker-compose.prod.yml`.
  The overlay adds production guards, makes secrets mandatory, and puts Caddy in front for TLS/HSTS; only
  ports 80/443 are published. See [DEPLOYMENT.md](../deployment/DEPLOYMENT.md).
- **AWS (Terraform, `infra/terraform`):** a VPC with one public subnet, an EC2 host (Ubuntu 24.04, IMDSv2,
  encrypted gp3, SSM-only access, no SSH), an Elastic IP, SSM SecureString secrets, daily EBS snapshots,
  auto-recover, and an optional Route 53 record and AWS Budget. Designed for *provision → demo → destroy*;
  about $70/month running 24×7. See [AWS.md](../deployment/AWS.md) and [COSTS.md](../deployment/COSTS.md).
- **Scale-out path (not implemented):** the same images on ECS Fargate or Kubernetes, with RDS PostgreSQL 16,
  ElastiCache Redis and an ALB. The application needs only connection-string changes. The Phase 0 plan named
  this as the target; the single-host design was chosen for cost and simplicity for the demo.

```mermaid
flowchart TB
  subgraph AWS["AWS account (Terraform)"]
    subgraph VPC["VPC 10.40.0.0/16 · public subnet"]
      EC2["EC2 t3.large · Docker Compose<br/>Caddy → frontend → api · workers · beat<br/>Postgres · Redis · Prometheus · Loki · Tempo · Grafana<br/>demo shop + chaos controller"]
    end
    SSM[(SSM Parameter Store<br/>SecureString secrets)]
    DLM[DLM daily snapshots]
    CW[CloudWatch auto-recover]
    BUD[AWS Budget]
  end
  User((Users)) -- "HTTPS (EIP / Route 53)" --> EC2
  EC2 -- "read at boot" --> SSM
  DLM -.-> EC2
  CW -.-> EC2
  EC2 -- "HTTPS" --> LLM[(LLM provider · optional)]
```

## 10. Key trade-offs

| Decision | Alternative | Why |
|---|---|---|
| Modular monolith + Celery | Microservices | Small team, shared domain; process-level scaling suffices |
| Structured telemetry queries only | Raw PromQL/LogQL from users | Enforces tenant label scoping and bounded cost; raw queries can bypass both |
| Prometheus scrape for demo metrics, OTLP for traces/logs | All-OTLP metrics | Exact, stable metric names for the detection catalogue; OTel still owns traces/logs |
| RLS in addition to app filters | App filters only | Defence in depth against a forgotten `WHERE org_id` |
| Deterministic detection/correlation before AI | AI-first triage | Reproducible, testable, explainable; AI cannot invent signals |
| Simulated/sandbox remediation | Real remediation | Safety boundary of v1 by design |
