# SENTINEL

**AI-assisted SRE and incident-response platform.** SENTINEL watches your services' metrics, logs and traces;
detects problems with deterministic rules; correlates evidence across signals, deployments and topology into
ranked candidate causes; and helps responders investigate, remediate safely, and learn from incidents.

The LLM is an *assistant*, not an operator:

- it only explains evidence that has already been assembled;
- every claim must cite that evidence, and the model abstains when the evidence is insufficient;
- it never executes anything.

Remediation runs from a closed action catalogue, requires four-eyes approval, and touches only sandbox services
(everything else is simulated).

## Features

- **Detection:** alert rules over a signal catalogue, Alertmanager and generic webhooks, deduplication and
  grouping, deterministic severity (base severity adjusted by service tier and blast radius), automatic incident
  creation, and escalation.
- **Incidents:** lifecycle state machine, timeline and notes, commander and owner, handovers, affected services,
  evidence, similar incidents, and runbook suggestions.
- **Correlation engine:** anomalous metrics, error logs, slow or erroring traces, recent deployments and
  dependency paths go into an evidence pack. Each item carries its provenance. The engine produces candidate
  causes with gaps and contradictions.
- **AI assistant:** summaries, hypotheses, diagnostics, handover notes, timelines and chat over the evidence
  pack. Citations are validated, abstention is built in, and token/USD budgets are enforced. Providers:
  Anthropic, OpenAI, OpenAI-compatible (e.g. Ollama), or none.
- **Actions:** diagnostics plus approval-gated remediation (rollback, restart, clear fault) via a sandbox
  controller, with a full audit trail.
- **Learning:** postmortems (draft → review → approve → publish, AI-assisted drafts, Markdown/JSON export),
  follow-ups, versioned runbooks, and an evaluation harness (replay and live) that measures detection,
  root-cause accuracy and abstention.
- **Observability explorers:** golden-signal metrics, a log explorer (Loki), traces with a waterfall view
  (Tempo), and a service dependency graph discovered from traces.
- **SaaS governance:** organisations, invitations, teams, role-based permissions, PostgreSQL row-level security,
  API keys, integrations with encrypted secrets, quotas and rate limits, retention, data export, organisation
  deletion with a grace period, feature flags, usage, and an audit log.
- **Demo environment:** a seven-service shop instrumented with OpenTelemetry, a load generator, and a chaos
  controller with 13 fault scenarios.

## Screenshots

Captured from the integration run in [docs/qa/INTEGRATION.md](docs/qa/INTEGRATION.md): a real partner-API outage,
detected from Prometheus data, grouped into one incident and correlated across metrics, logs and traces.

| Overview | Incident |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Incident detail](docs/screenshots/incident-detail.png) |
| **Correlation: ranked candidate causes with cited evidence** | **Services and health** |
| ![Correlation](docs/screenshots/incident-correlation.png) | ![Services](docs/screenshots/services.png) |

## Verification

Results as recorded on 2026-12-10 (details in [docs/qa/QA_REPORT.md](docs/qa/QA_REPORT.md)):

- 108 backend tests (unit and integration on PostgreSQL with RLS) and 12 Playwright end-to-end tests pass, the
  latter including an accessibility and layout sweep of 20 pages at three viewport sizes in both themes.
- Five chaos scenarios run end to end against real Prometheus, Alertmanager, Loki, Tempo and an OpenTelemetry
  Collector: detected in 75–136 s, one incident each, remediation only after a second approver. The faulty
  service was ranked first in 4 of 5 scenarios; the miss and its cause are documented.
- 16 defects were found and fixed during validation, each with a regression test
  ([docs/qa/AUDIT.md](docs/qa/AUDIT.md)), along with eight known limitations.
- CI runs lint, types, tests, the replay evaluation gate, SAST, dependency and secret scans, Terraform validation
  and image builds.

## Architecture at a glance

```mermaid
flowchart LR
  B[Browser] --> FE[Next.js console<br/>+ /api proxy]
  FE --> API[FastAPI modular monolith]
  API --> PG[(PostgreSQL 16 + RLS)]
  API --> RD[(Redis)]
  RD --> WK[Celery workers<br/>detection · correlation · actions · ai · maintenance · evaluation]
  BT[Celery beat] --> RD
  WK --> PG
  WK --> PROM[Prometheus] & LOKI[Loki] & TEMPO[Tempo]
  WK --> LLM[(LLM provider, optional)]
  WK --> CHAOS[Sandbox / chaos controller]
  DEMO[Demo services + loadgen] --> OTEL[OTel collector] --> PROM & LOKI & TEMPO
  AM[Alertmanager] --> API
```

Details: [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md).

## Quick start (local, Docker)

Requirements: Docker Engine 24 or later with Compose v2, about 8 GiB of free RAM, and ports 3000, 3001, 8000,
8025, 8080, 8095 and 9090 free on 127.0.0.1.

```bash
git clone <repo-url> sentinel && cd sentinel
cp .env.example .env
docker compose up -d --build
docker compose up -d --wait api frontend      # returns once the API and console report healthy
```

The first build takes several minutes. The `migrate` service applies database migrations and seeds the demo
organisation before the API starts.

| URL | What |
|---|---|
| http://localhost:3000 | SENTINEL console. Sign in as `admin@sentinel.dev` / `sentinel-demo-password`, or register a new account |
| http://localhost:8000/api/docs | API reference (Swagger UI) |
| http://localhost:3001 | Grafana (anonymous viewer) |
| http://localhost:8025 | Mailpit: verification, reset and invitation e-mails |
| http://localhost:9090 | Prometheus |
| http://localhost:8080 | Demo shop gateway (traffic is generated automatically) |

To see an incident end to end, inject a fault:

```bash
TOKEN=$(grep '^SENTINEL_SANDBOX_CONTROLLER_TOKEN=' .env | cut -d= -f2-)   # the chaos controller's token
curl -X POST -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" \
  -d '{"duration_seconds": 600}' http://127.0.0.1:8095/scenarios/elevated_error_rate/start
```

Then watch **Alerts → Incidents** in the console.

To enable AI, set `SENTINEL_LLM_PROVIDER`, `SENTINEL_LLM_MODEL` and `SENTINEL_LLM_API_KEY` in `.env`, then run
`docker compose up -d`. See [docs/ai/AI_PROVIDERS.md](docs/ai/AI_PROVIDERS.md).

Stop with `docker compose down`. Add `-v` to also delete all data.

## Development without containers for the app

```bash
docker compose up -d postgres redis mailpit prometheus loki tempo otel-collector   # dependencies only

cd backend
uv sync --frozen
cat > .env <<'EOF'
SENTINEL_DATABASE_URL=postgresql+asyncpg://sentinel_app:sentinel-app-local@localhost:5432/sentinel
SENTINEL_MIGRATION_DATABASE_URL=postgresql+asyncpg://sentinel:sentinel-owner-local@localhost:5432/sentinel
SENTINEL_LOG_JSON=false
SENTINEL_DEMO_ADMIN_PASSWORD=sentinel-demo-password
EOF
uv run alembic upgrade head
uv run python -m app.cli seed-demo
uv run uvicorn app.main:app --reload --port 8000                                     # terminal 1
uv run celery -A app.workers.celery_app worker -Q detection,correlation,actions,ai,maintenance,evaluation -c 4   # terminal 2
uv run celery -A app.workers.celery_app beat                                         # terminal 3

cd ../frontend
npm ci
BACKEND_URL=http://localhost:8000 npm run dev                                       # http://localhost:3000
```

## Documentation

| Topic | Document |
|---|---|
| Product requirements | [docs/product/PRD.md](docs/product/PRD.md) |
| Architecture, data model, domain rules | [docs/architecture/](docs/architecture/) |
| API conventions and endpoint list | [API.md](docs/architecture/API.md), [API_ENDPOINTS.md](docs/reference/API_ENDPOINTS.md) |
| Environment variables | [docs/reference/ENVIRONMENT.md](docs/reference/ENVIRONMENT.md) |
| Security model and production checklist | [SECURITY_MODEL.md](docs/security/SECURITY_MODEL.md), [SECURITY_CHECKLIST.md](docs/security/SECURITY_CHECKLIST.md) |
| AI safety, providers and failure handling | [AI_SAFETY.md](docs/ai/AI_SAFETY.md), [AI_PROVIDERS.md](docs/ai/AI_PROVIDERS.md) |
| Testing | [docs/development/TESTING.md](docs/development/TESTING.md) |
| Production deployment | [docs/deployment/DEPLOYMENT.md](docs/deployment/DEPLOYMENT.md) |
| AWS with Terraform (provision / teardown) | [docs/deployment/AWS.md](docs/deployment/AWS.md) |
| Cost assumptions | [docs/deployment/COSTS.md](docs/deployment/COSTS.md) |
| Operations, backups, secret rotation, troubleshooting | [docs/operations/OPERATIONS.md](docs/operations/OPERATIONS.md) |
| Data retention | [docs/operations/DATA_RETENTION.md](docs/operations/DATA_RETENTION.md) |
| Evaluation dataset | [evaluation/README.md](evaluation/README.md) |
| Handover status and known limitations | [docs/HANDOVER.md](docs/HANDOVER.md) |
| QA report, audit, integration run, performance | [QA_REPORT.md](docs/qa/QA_REPORT.md), [AUDIT.md](docs/qa/AUDIT.md), [INTEGRATION.md](docs/qa/INTEGRATION.md), [PERFORMANCE.md](docs/qa/PERFORMANCE.md) |
| Project overview, demo script, design trade-offs | [docs/PORTFOLIO.md](docs/PORTFOLIO.md) |

## Repository layout

```
backend/            FastAPI app (app/modules/*), Celery workers, Alembic migrations, tests
frontend/           Next.js console, generated API types, Playwright specs (e2e/)
demo/               Demo shop services, load generator, chaos/sandbox controller
evaluation/         Versioned evaluation scenarios (datasets/v1) and generator
infra/              Observability configs, Postgres init, Caddy, Terraform (modules + environments/demo)
scripts/            Secrets generation, production start, backup/restore, quality gates, doc generators,
                    integration harness (scripts/integration) and scenario driver
docs/               Product, architecture, API, security, AI, deployment, operations
docker-compose.yml  Full local/demo stack;  docker-compose.prod.yml: production overlay
```

## License

No license file is included yet. Add one before distributing.
