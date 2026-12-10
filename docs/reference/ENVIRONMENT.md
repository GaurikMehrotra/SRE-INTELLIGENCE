# Environment reference

Every setting SENTINEL reads, where it is read, and its default. `scripts/check_env_docs.py` checks (in CI) that
every backend setting is listed here.

- **Backend** (API, workers, beat, migrations) — `backend/app/core/config.py`. Each setting is read from
  `SENTINEL_<NAME>`, either from the environment or from `backend/.env`. Booleans accept
  `true/false/1/0`. List settings take comma-separated text.
- **Compose-level** variables are only used for interpolation inside `docker-compose.yml` and
  `docker-compose.prod.yml`. They are read from `.env`, from `--env-file`, or from the shell.
- **Frontend** variables are read by the Next.js server at runtime, not at build time.
- **Secrets** are marked 🔒. Never commit them. Production values come from `scripts/generate-secrets.sh` or
  from Terraform-managed SSM parameters (see [AWS.md](../deployment/AWS.md)).

## Backend — runtime

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_ENV` | `development` | `development`, `test`, `staging` or `production`. `production` turns on the production guards: a strong JWT secret, encryption keys and secure cookies are all required, and start-up fails without them. |
| `SENTINEL_SERVICE_NAME` | `sentinel-api` | Service name in logs, metrics and traces. Compose sets one per worker. |
| `SENTINEL_VERSION` | `1.0.0` | Reported by `/health/ready`. |
| `SENTINEL_LOG_LEVEL` | `INFO` | Python log level. |
| `SENTINEL_LOG_JSON` | `true` | JSON logs. Set `false` for human-readable local logs. |
| `SENTINEL_EXPOSE_API_DOCS` | `true` | Serves `/api/docs` and `/api/openapi.json`. The production overlay sets it to `false`. |
| `SENTINEL_FRONTEND_URL` | `http://localhost:3000` | Base URL used in e-mail links (`/verify-email`, `/reset-password`, `/accept-invite`). |
| `SENTINEL_PUBLIC_API_URL` | *(empty → frontend URL)* | Base URL shown for inbound webhook endpoints in Integrations. |
| `SENTINEL_CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins. The browser normally talks to the API same-origin through the frontend proxy. |

## Backend — database and Redis

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_DATABASE_URL` 🔒 | `postgresql+asyncpg://sentinel_app:sentinel_app@localhost:5432/sentinel` | Application connection. It must use the **non-owner** role, so that row-level security applies. |
| `SENTINEL_MIGRATION_DATABASE_URL` 🔒 | *(empty → database URL)* | Schema-owner connection, used by Alembic and `seed-demo`. |
| `SENTINEL_DB_APP_ROLE` | `sentinel_app` | Role that migrations grant table privileges to. |
| `SENTINEL_DB_POOL_SIZE` | `10` | SQLAlchemy pool size per process. |
| `SENTINEL_DB_MAX_OVERFLOW` | `10` | Extra connections allowed above the pool size. |
| `SENTINEL_DB_POOL_RECYCLE_SECONDS` | `1800` | Connection recycle age. |
| `SENTINEL_DB_STATEMENT_TIMEOUT_MS` | `15000` | Per-statement timeout. |
| `SENTINEL_REDIS_URL` | `redis://localhost:6379/1` | Rate limits, caches and short-lived state. |
| `SENTINEL_CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker. |
| `SENTINEL_CELERY_RESULT_BACKEND` | `redis://localhost:6379/0` | Celery result backend. |

## Backend — security

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_JWT_SECRET` 🔒 | dev-only value | HMAC key for access tokens. Production requires at least 32 random characters. |
| `SENTINEL_ENCRYPTION_KEYS` 🔒 | *(empty)* | Comma-separated Fernet keys for integration secrets and API-provider keys. The first key encrypts; all keys decrypt, which allows rotation. Required in production. |
| `SENTINEL_ACCESS_TOKEN_TTL_MINUTES` | `15` | Access-cookie lifetime. |
| `SENTINEL_REFRESH_TOKEN_TTL_DAYS` | `14` | Refresh-token lifetime. Refresh tokens rotate on every use. |
| `SENTINEL_COOKIE_SECURE` | `false` | `Secure` flag on auth cookies. Must be `true` in production, which requires HTTPS. |
| `SENTINEL_COOKIE_DOMAIN` | *(host-only)* | Cookie domain. Leave it empty unless the API and frontend share a parent domain. |
| `SENTINEL_REQUIRE_EMAIL_VERIFICATION` | `false` | Blocks sign-in until the e-mail address is verified. Needs working SMTP. |
| `SENTINEL_LOGIN_MAX_FAILURES` | `10` | Failed logins before a temporary lock. |
| `SENTINEL_LOGIN_LOCK_MINUTES` | `15` | Lock duration. |
| `SENTINEL_OUTBOUND_ALLOWED_HOSTS` | *(empty = any public host)* | Comma-separated host allow-list for outbound integration calls (telemetry backends, webhooks, LLM base URLs). Private and loopback addresses are always validated separately. |
| `SENTINEL_RATE_LIMIT_LOGIN_PER_IP` | `20` | Login attempts per IP per minute. |
| `SENTINEL_RATE_LIMIT_REGISTER_PER_IP` | `10` | Sign-ups per IP per **hour**. Raise it for automated end-to-end runs. |
| `SENTINEL_RATE_LIMIT_DEFAULT_PER_USER` | `1200` | API requests per actor (user or API key) per organisation per minute when the organisation has no quota row. Organisation quotas (Settings → Quotas) override it. |
| `SENTINEL_RATE_LIMIT_AI_PER_USER` | `20` | AI analysis requests per user per minute. |

## Backend — e-mail

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_SMTP_HOST` | `localhost` | SMTP relay. Compose uses `mailpit`, which captures mail at http://localhost:8025. |
| `SENTINEL_SMTP_PORT` | `1025` | SMTP port. |
| `SENTINEL_SMTP_USERNAME` | *(none)* | SMTP auth user. |
| `SENTINEL_SMTP_PASSWORD` 🔒 | *(none)* | SMTP auth password. |
| `SENTINEL_SMTP_STARTTLS` | `false` | Use STARTTLS. |
| `SENTINEL_SMTP_FROM` | `SENTINEL <no-reply@sentinel.local>` | Sender. |

## Backend — telemetry

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_ALLOW_PLATFORM_DEFAULTS` | `true` | Lets organisations without their own Prometheus, Loki, Tempo or LLM integration use the platform defaults below. |
| `SENTINEL_PROMETHEUS_URL` | `http://localhost:9090` | Platform-default Prometheus. |
| `SENTINEL_LOKI_URL` | `http://localhost:3100` | Platform-default Loki. |
| `SENTINEL_TEMPO_URL` | `http://localhost:3200` | Platform-default Tempo. |
| `SENTINEL_TELEMETRY_TIMEOUT_SECONDS` | `10` | Per-request timeout to telemetry back-ends (connect timeout is 3 s). |
| `SENTINEL_TELEMETRY_RETRIES` | `2` | Retries with backoff on transport errors and 5xx. |
| `SENTINEL_TELEMETRY_CACHE_SECONDS` | `10` | Query result cache TTL. |
| `SENTINEL_OTEL_ENABLED` | `false` | Export SENTINEL's own traces over OTLP. |
| `SENTINEL_OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` | OTLP/HTTP endpoint. |

## Backend — AI provider

See [AI_PROVIDERS.md](../ai/AI_PROVIDERS.md) for behaviour and failure handling. An organisation can override all of
these with its own *LLM* integration.

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_LLM_PROVIDER` | `none` | `none`, `anthropic`, `openai` or `openai_compatible`. With `none`, AI requests are recorded with status `disabled`. |
| `SENTINEL_LLM_MODEL` | *(empty)* | Model identifier sent to the provider. |
| `SENTINEL_LLM_API_KEY` 🔒 | *(none)* | Provider API key. Optional for `openai_compatible` (e.g. local Ollama). |
| `SENTINEL_LLM_BASE_URL` | *(provider default)* | Override the API base URL. Required for `openai_compatible`. |
| `SENTINEL_LLM_TIMEOUT_SECONDS` | `60` | Per-call timeout. |
| `SENTINEL_LLM_MAX_RETRIES` | `2` | Retries on timeouts, 429 and 5xx. |
| `SENTINEL_LLM_MAX_OUTPUT_TOKENS` | `2000` | Output token cap per call. |
| `SENTINEL_LLM_MAX_INPUT_CHARS` | `60000` | Evidence context is truncated to this size. |
| `SENTINEL_LLM_PRICE_PER_1K_INPUT_USD` | `0.003` | Used to estimate cost for usage and budget accounting. **Set it to your model's real price.** |
| `SENTINEL_LLM_PRICE_PER_1K_OUTPUT_USD` | `0.015` | As above, for output tokens. |

## Backend — engines, sandbox and demo

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_DETECTION_INTERVAL_SECONDS` | `30` | Alert rule evaluation cadence (beat). |
| `SENTINEL_DEPENDENCY_DISCOVERY_INTERVAL_SECONDS` | `120` | Trace-based dependency discovery cadence. |
| `SENTINEL_HEALTH_SNAPSHOT_INTERVAL_SECONDS` | `60` | Service health snapshot cadence. |
| `SENTINEL_EVALUATION_DATASET_DIR` | `../evaluation/datasets` | Evaluation scenarios. In containers this is `/app/evaluation/datasets`. |
| `SENTINEL_EXPORT_DIR` | `/tmp/sentinel-exports` | Where organisation data exports are written. Compose mounts the `exports-data` volume at `/data/exports`. |
| `SENTINEL_ORG_DELETION_GRACE_DAYS` | `7` | Days an organisation stays read-only in `pending_deletion` before it is purged. |
| `SENTINEL_SANDBOX_CONTROLLER_URL` | `http://localhost:8095` | Chaos/sandbox controller that sandbox-mode actions call. |
| `SENTINEL_SANDBOX_CONTROLLER_TOKEN` 🔒 | *(none)* | Bearer token for the controller. Must match the controller's `CHAOS_TOKEN`. |
| `SENTINEL_DEMO_ADMIN_EMAIL` | `admin@sentinel.dev` | Demo owner account created by `seed-demo`. |
| `SENTINEL_DEMO_ADMIN_PASSWORD` 🔒 | *(none → no demo user)* | Its password. |
| `SENTINEL_DEMO_ALERTMANAGER_TOKEN` 🔒 | *(none)* | Token of the seeded Alertmanager integration. Must match `infra/observability/alertmanager/alertmanager.yml`; in production it is rendered automatically by `scripts/prod-up.sh`. |
| `SENTINEL_DEMO_DEPLOY_TOKEN` 🔒 | *(none)* | Token of the seeded deployment-webhook integration that the chaos controller uses. |

## Compose-level variables

| Variable | Used by | Description |
|---|---|---|
| `POSTGRES_USER` / `POSTGRES_DB` | postgres, migrate | Schema owner and database name (`sentinel`). |
| `POSTGRES_PASSWORD` 🔒 | postgres, migrate | Owner password. Required by the production overlay. |
| `SENTINEL_APP_DB_USER` / `SENTINEL_APP_DB_PASSWORD` 🔒 | postgres init, backend | Least-privilege application role, created by `infra/postgres/init-app-role.sh` on the **first** start of an empty volume. |
| `GRAFANA_ADMIN_PASSWORD` 🔒 | grafana | Grafana admin password. Anonymous viewer access is on locally and off in production. |
| `PROMETHEUS_RETENTION` | prometheus | TSDB retention (default `15d`). |
| `SENTINEL_DOMAIN` | prod overlay, Caddy | Public hostname. Sets `SENTINEL_FRONTEND_URL` and `SENTINEL_CORS_ORIGINS` to `https://<domain>`. |
| `ACME_EMAIL` | Caddy | Let's Encrypt contact. |

## Frontend (Next.js server)

| Variable | Default | Description |
|---|---|---|
| `BACKEND_URL` | *(required)* | API base URL that the same-origin proxy (`/api/*`) forwards to, e.g. `http://api:8000`. Without it, the proxy answers 502 `proxy_misconfigured`. |
| `PORT` / `HOSTNAME` | `3000` / `0.0.0.0` | Listen address (set in the Dockerfile). |

## Demo services (`demo/`, set by Compose)

`SERVICE_NAME`, `SERVICE_VERSION`, `SENTINEL_TENANT`, `DEPLOYMENT_ENVIRONMENT`, `OTEL_EXPORTER_OTLP_ENDPOINT`,
`DEMO_DB_DSN`, `DEMO_REDIS_URL`, `DB_POOL_MAX`, `HTTP_TIMEOUT_SECONDS`, `MEMORY_LIMIT_BYTES`, `PORT`, `CHAOS_TOKEN`
(= `SENTINEL_SANDBOX_CONTROLLER_TOKEN`), `SENTINEL_DEPLOY_WEBHOOK_URL`, `SENTINEL_DEPLOY_WEBHOOK_TOKEN`
(= `SENTINEL_DEMO_DEPLOY_TOKEN`), `LOADGEN_TARGET`, `LOADGEN_RPS`, `HOST` (listen address, default `0.0.0.0`; use `127.0.0.1` outside a
container). Workers also set `PROMETHEUS_MULTIPROC_DIR`; `SENTINEL_WORKER_METRICS_ADDR` (default `0.0.0.0`) is the
address of the worker's aggregated metrics endpoint on port 9100.

## Tests

| Variable | Default | Description |
|---|---|---|
| `SENTINEL_TEST_ADMIN_DSN` | `postgresql://sentinel:sentinel@localhost:5432/postgres` | Superuser/owner DSN that the backend test suite uses to create a throw-away database. |
| `SENTINEL_TEST_APP_USER` / `SENTINEL_TEST_APP_PASSWORD` | `sentinel_app` / `sentinel_app` | Non-owner role used by the tests (RLS applies to it). It must already exist. |
| `SENTINEL_TEST_DB` | `sentinel_test` | Name of the test database (dropped and recreated). |
| `E2E_BASE_URL` | `http://localhost:3000` | Frontend URL for Playwright. |
| `PLAYWRIGHT_CHROMIUM_PATH` | *(Playwright's own browser)* | Use an already-installed Chromium for Playwright. |
