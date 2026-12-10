# Testing

| Layer | Tool | Where | Runs in CI |
|---|---|---|---|
| Backend lint / format | ruff | `backend/` | yes |
| Backend types | mypy (strict) | `backend/app` | yes |
| Migrations ↔ models | `alembic check` | `backend/` | yes |
| Backend unit + integration tests | pytest (real Postgres with RLS, real Redis) | `backend/tests` | yes |
| SAST / dependencies | bandit, pip-audit, npm audit, Trivy, gitleaks | repo | yes |
| Settings documented | `scripts/check_env_docs.py` | repo | yes |
| API contract | `export-openapi` + `api:generate` drift checks, `gen_api_reference.py --check` | repo | yes |
| AI/correlation regression | `python -m app.cli evaluate-replay --min-pass-rate 0.9` | `backend/` | yes |
| Frontend lint / types / build | eslint, tsc, `next build` | `frontend/` | yes |
| End-to-end critical journeys | Playwright | `frontend/e2e` | opt-in (`workflow_dispatch` or the `run-e2e` PR label) |
| Terraform | `fmt -check`, `validate` | `infra/terraform` | yes |

`scripts/check.sh` runs the local equivalents of the backend, contract, frontend and evaluation gates in one go.

## Backend

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), PostgreSQL 16, and Redis 7. The easiest source
for Postgres and Redis is the Compose services:

```bash
docker compose up -d postgres redis
```

The tests create and drop their own database (`sentinel_test`) through an owner DSN. They connect as the
non-owner `sentinel_app` role, so row-level security is exercised for real. With the Compose defaults:

```bash
cd backend
uv sync --frozen
export SENTINEL_TEST_ADMIN_DSN=postgresql://sentinel:sentinel-owner-local@localhost:5432/postgres
export SENTINEL_TEST_APP_PASSWORD=sentinel-app-local      # role created by infra/postgres/init-app-role.sh
uv run ruff check app tests && uv run ruff format --check app tests
uv run mypy app
uv run pytest -q                                          # all tests
uv run pytest -q tests/unit                               # no database needed
uv run bandit -q -r app -ll
SENTINEL_MIGRATION_DATABASE_URL=postgresql+asyncpg://sentinel:sentinel-owner-local@localhost:5432/sentinel \
  uv run alembic check                                    # needs the database upgraded to head
uv run python -m app.cli evaluate-replay --dataset v1 --min-pass-rate 0.9
```

Tests use Redis database 15 and an in-memory Celery broker. They never call external LLMs or telemetry
back-ends; providers are faked through `registry.OVERRIDES` and HTTP transports.

## Frontend

```bash
cd frontend
npm ci
npm run lint          # eslint, zero warnings allowed
npm run typecheck     # tsc --noEmit
npm run build         # production build
```

After changing backend routes or schemas:

```bash
(cd backend && uv run python -m app.cli export-openapi)   # writes frontend/openapi.json
(cd frontend && npm run api:generate)                     # regenerates src/lib/api/schema.d.ts
```

Commit both files. CI fails if they are stale.

## End-to-end (Playwright)

The specs in `frontend/e2e/` drive a **running** stack; they do not start one. Each spec signs up fresh users,
so raise the per-IP sign-up limit on the stack under test:

```bash
cp .env.example .env
sed -i 's/^SENTINEL_RATE_LIMIT_REGISTER_PER_IP=.*/SENTINEL_RATE_LIMIT_REGISTER_PER_IP=1000/' .env
docker compose up -d --build --wait api frontend
cd frontend
npx playwright install --with-deps chromium        # once
E2E_BASE_URL=http://localhost:3000 npm run test:e2e
```

To reuse an already-installed Chromium instead of downloading one, set `PLAYWRIGHT_CHROMIUM_PATH=/path/to/chrome`.

| Spec | Journey |
|---|---|
| `auth.spec.ts` | Register → create organisation → sign out → wrong password rejected → sign in again; anonymous visitors are redirected to sign-in |
| `incident.spec.ts` | Declare an incident with a service and severity → investigating → add a timeline note → resolve with a resolution summary |
| `alert-rules.spec.ts` | Create an alert rule (signal, threshold) → see it listed → delete it via confirmation |
| `tenancy.spec.ts` | A member of organisation B cannot open organisation A's workspace |

Coverage is deliberately limited to these critical journeys. Telemetry explorers, AI analysis, actions and
approvals, postmortems, evaluation and administration are exercised by backend tests and were smoke-checked
manually, but have no Playwright specs yet.

## Manual smoke check

After `docker compose up`, sign in as the demo owner (`admin@sentinel.dev` / `sentinel-demo-password`) and:

1. Inject a fault through the chaos controller. `GET /scenarios` lists the 13 scenarios, e.g. `elevated_error_rate`,
   `database_slowdown`, `bad_deployment`, `memory_pressure`:

   ```bash
   TOKEN=$(grep '^SENTINEL_SANDBOX_CONTROLLER_TOKEN=' .env | cut -d= -f2-)   # the chaos controller's token
   curl -X POST -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" \
     -d '{"duration_seconds": 600}' http://127.0.0.1:8095/scenarios/elevated_error_rate/start
   ```

   Watch Alerts: an alert should fire, and an incident should open after the rule's pending period (a few
   minutes). Stop the fault with `POST /scenarios/stop-all`.
2. Open the incident: Correlation shows ranked candidate causes, and Evidence lists metrics, logs and traces.
3. With an LLM configured, AI assistant → Run analysis returns a cited result or an abstention.
4. Propose a remediation, approve it as a second user, and see the result in Actions.
5. Resolve the incident and draft a postmortem.
