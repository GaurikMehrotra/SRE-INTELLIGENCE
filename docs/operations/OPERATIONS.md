# Operations guide

The commands below assume the working directory is the repository root on the host. For production, prefix
Compose commands with the production files:

```bash
alias dc='docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml'
```

Locally, plain `docker compose` is enough.

## Services and responsibilities

| Service | Role | Healthy when |
|---|---|---|
| `postgres` | System of record. RLS isolates tenants. | `pg_isready` |
| `redis` | Celery broker, rate limits, short caches (AOF on) | `redis-cli ping` |
| `migrate` | One-shot: `alembic upgrade head` plus `seed-demo` | exits 0 |
| `api` | FastAPI on :8000 | `GET /health/ready` returns 200 (checks DB and Redis) |
| `worker-core` | Queues `detection`, `correlation`, `actions` | metrics on :9100; `celery inspect ping` |
| `worker-ai` | Queue `ai` (LLM calls) | same |
| `worker-maintenance` | Queues `maintenance` (retention, org purge, exports, e-mail) and `evaluation` | same |
| `beat` | Scheduler, **exactly one instance** | logs `Scheduler: Sending due task` |
| `frontend` | Next.js console and same-origin `/api` proxy | `GET /healthz` |
| `caddy` (prod) | TLS, HSTS | certificate issued, 443 answers |
| Prometheus, Loki, Tempo, OTel collector, Alertmanager, Grafana | Telemetry for the demo services and SENTINEL itself | UIs on loopback |

The beat schedule is in `app/workers/celery_app.py`:

| Job | When |
|---|---|
| Rule evaluation | every `SENTINEL_DETECTION_INTERVAL_SECONDS` (30 s) |
| Escalation checks | every minute |
| Service-health snapshots | every 60 s |
| Dependency discovery from traces | every 120 s |
| Retention purge | 03:17 UTC |
| Purge of organisations past their deletion grace period | 03:47 UTC |

## Health checks

```bash
dc ps                                              # every service up / healthy
curl -fsS http://127.0.0.1:8000/health/ready       # {"status":"ok","checks":{...}}
dc exec worker-core celery -A app.workers.celery_app inspect ping
dc exec worker-core celery -A app.workers.celery_app inspect active_queues
dc logs --since 10m beat | grep "Sending due task"
```

Grafana's **SENTINEL platform** dashboard (`127.0.0.1:3001`) shows API request rate by route, 5xx rate and p95
latency, detection evaluations, correlation run duration (p95) and AI requests by status. Token counters
(`sentinel_ai_tokens_total`) are available in Prometheus. Prometheus scrapes `api:8000/metrics` and each worker on
`:9100`.

## Logs

All SENTINEL processes log JSON to stdout. API log lines carry the `request_id`, which is also returned in the
`X-Request-ID` header and in every error envelope. Secrets and tokens are redacted before logging.

```bash
dc logs -f api worker-core worker-ai
dc logs api | grep '"request_id":"req_…"'        # the request id is shown in every UI error
```

## Backups and restore

- **Logical (application-consistent):** `scripts/backup-db.sh [compose args]` writes
  `backups/sentinel-<UTC>.dump`, a `pg_dump` custom-format archive. Run it before every upgrade, and copy it
  off the host.
- **Volume level (AWS):** daily EBS snapshots via DLM, 7 kept.
- **Restore:**

  ```bash
  dc stop api worker-core worker-ai worker-maintenance beat
  scripts/restore-db.sh backups/sentinel-<UTC>.dump --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml
  dc up -d --wait
  ```

  Restore requires the **same** `SENTINEL_ENCRYPTION_KEYS`, or the integration secrets can no longer be decrypted.
  Keep the keys with the backups, but stored separately.
- Prometheus, Loki and Tempo data is not backed up; it is telemetry with a bounded retention.

## Rotate secrets

| Secret | Procedure | Effect |
|---|---|---|
| `SENTINEL_JWT_SECRET` | Change the value and restart `api`. | Access tokens are invalidated. Refresh tokens are stored hashed in the database and still work, so users are silently re-issued tokens. |
| `SENTINEL_ENCRYPTION_KEYS` | **Prepend** a new key (`new,old`) and restart the API and workers. New writes use the new key; old ciphertexts still decrypt. To retire the old key, re-save or rotate each integration secret (Integrations → Rotate token / edit), then drop the old key. | No downtime. There is no bulk re-encrypt command. |
| `SENTINEL_APP_DB_PASSWORD` | `dc exec postgres psql -U sentinel -c "ALTER ROLE sentinel_app PASSWORD '<new>'"`, update the env file, then `scripts/prod-up.sh`. | Brief reconnects. |
| `POSTGRES_PASSWORD` | `ALTER ROLE sentinel PASSWORD '<new>'`, update the env file, redeploy. | Only `migrate` uses it. |
| Webhook / integration tokens | Integrations → Rotate token. Update the sender (Alertmanager, CI). For the demo Alertmanager token, change `SENTINEL_DEMO_ALERTMANAGER_TOKEN` and rerun `scripts/prod-up.sh` (which re-renders the config and re-seeds). | Old token rejected immediately. |
| API keys | Organisation → Integrations → API keys: revoke and create. | — |
| LLM API key | Edit the LLM integration, or `SENTINEL_LLM_API_KEY`, then restart `worker-ai`. | — |

The Postgres environment variables are only applied when the data volume is **first initialised**. Later
password changes must go through `ALTER ROLE`.

## Data lifecycle

- **Retention:** per-organisation retention days (Settings → Retention) are enforced nightly by
  `purge_retention`. Telemetry back-end retention is configured separately (`PROMETHEUS_RETENTION`, and the
  Loki/Tempo configs under `infra/observability/`).
- **Exports:** Settings → Exports builds a ZIP of the organisation's data on the `maintenance` queue into
  `SENTINEL_EXPORT_DIR`, the `exports-data` volume.
- **Organisation deletion:** the owner schedules it (Settings → Danger zone). The org becomes read-only
  (`pending_deletion`), and is purged after `SENTINEL_ORG_DELETION_GRACE_DAYS`. It can be cancelled during the
  grace period.
- **Audit log:** append-only and cursor-paginated (Audit page). It is retained with the organisation.

## Scaling notes

- `api` is stateless. Run more replicas behind the proxy if needed; size the Postgres pool so that
  `replicas × (pool + overflow)` stays below `max_connections`.
- Workers: raise `-c` or add replicas per queue. `ai` is I/O-bound (provider latency); `correlation` is CPU and
  telemetry bound.
- **Never run more than one `beat`.**
- Beyond one host, move Postgres and Redis to managed services (RDS, ElastiCache) and run the containers on
  ECS or Kubernetes. The application needs no code changes. Point `SENTINEL_DATABASE_URL` and `SENTINEL_REDIS_URL`
  at the new endpoints and run `alembic upgrade head` once per release.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| UI shows "backend_unavailable" (502) | `api` down or `BACKEND_URL` wrong | `dc ps api`, `dc logs api` |
| Sign-in works but you are immediately signed out | `SENTINEL_COOKIE_SECURE=true` over plain HTTP | Use HTTPS, or `false` locally only |
| API exits at start-up with "must be set in production" | Production guards | Set the JWT secret (≥ 32 chars), encryption keys, secure cookies |
| No alerts or incidents from the demo | Detection worker or beat not running, or Prometheus unreachable | `inspect ping`, beat logs, Organisation → Integrations → *Effective sources* |
| Alertmanager alerts rejected with 401 | Token mismatch between `alertmanager.yml` and the integration | Rerun `scripts/prod-up.sh` (prod), or align `SENTINEL_DEMO_ALERTMANAGER_TOKEN` (local) |
| Explorer pages show "loki is unavailable" | Telemetry back-end down or wrong URL | Check the integration URL and `SENTINEL_TELEMETRY_TIMEOUT_SECONDS` |
| AI analyses stay `pending` | `worker-ai` not consuming | `dc up -d worker-ai`; see [AI_PROVIDERS.md](../ai/AI_PROVIDERS.md) |
| "Too many registrations" | Per-IP sign-up limit | `SENTINEL_RATE_LIMIT_REGISTER_PER_IP` |
| `migrate` fails with permission errors | The app role was not created (volume initialised by an older setup) | Run `infra/postgres/init-app-role.sh` manually, or recreate the volume (dev only) |
