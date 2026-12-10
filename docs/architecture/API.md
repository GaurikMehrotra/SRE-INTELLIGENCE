# SENTINEL — API Contracts

- Base path: `/api/v1`. JSON only. The live OpenAPI document is served at `/api/openapi.json`, Swagger UI at
  `/api/docs` and ReDoc at `/api/redoc` (disabled in production unless `SENTINEL_EXPOSE_API_DOCS=true`).
- Tenant routes: `/api/v1/orgs/{org_id}/…`.
- Auth: session cookies (browser, CSRF header required on unsafe methods) or `Authorization: Bearer snl_…`
  API key.
- Errors: `{"error": {"code": "not_found", "message": "…", "details": {…}, "request_id": "…"}}` with standard
  HTTP status codes (400 validation, 401, 403, 404, 409 conflict/state, 422 schema, 429 rate/quota, 503 backend).
- Pagination: `?limit=50&offset=0` (limit ≤ 100) → `{"items": [...], "total": n, "limit": l, "offset": o}`.
- Every response carries `X-Request-ID`.
- The audit log uses cursor pagination (`?cursor=…` → `next_cursor`) instead of offsets.
- Inbound webhooks authenticate with the integration token, sent as `Authorization: Bearer <token>` or
  `X-Sentinel-Token: <token>`.
- **Complete, generated endpoint list:** [reference/API_ENDPOINTS.md](../reference/API_ENDPOINTS.md).
- **Frontend contract:** `python -m app.cli export-openapi` writes `frontend/openapi.json`, and
  `npm run api:generate` turns it into `frontend/src/lib/api/schema.d.ts`, which types every frontend call
  (`openapi-fetch`). CI fails if either file is out of date, so the frontend cannot drift from the API without a
  type error. The browser calls the API same-origin through the Next.js proxy at `/api/*`.

## Platform

| Method | Path | Description |
|---|---|---|
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Readiness (DB, Redis; telemetry backends reported, not required) |
| GET | `/metrics` | Prometheus metrics of SENTINEL itself |

## Auth (`/api/v1/auth`)

| Method | Path | Description |
|---|---|---|
| POST | `/register` | Create account (sends verification email) |
| POST | `/login` | Email/password → cookies |
| POST | `/logout` | Revoke current session |
| POST | `/refresh` | Rotate refresh token |
| GET | `/me` | Current user + memberships |
| PATCH | `/me` | Update profile (name, timezone) |
| POST | `/me/password` | Change password (revokes other sessions) |
| GET | `/sessions` · DELETE `/sessions/{id}` | List / revoke sessions |
| POST | `/verify-email` · `/resend-verification` | Email verification |
| POST | `/forgot-password` · `/reset-password` | Password reset |
| GET | `/invitations/{token}` · POST `/invitations/accept` | Inspect / accept invitation |

## Organisations (`/api/v1/orgs`)

| Method | Path | Permission |
|---|---|---|
| GET / POST | `/orgs` | authenticated |
| GET / PATCH | `/orgs/{org_id}` | `org:read` / `org:update` |
| POST | `/orgs/{org_id}/deletion` · DELETE `/orgs/{org_id}/deletion` | `org:delete` (request / cancel) |
| GET | `/orgs/{org_id}/members` | `members:read` |
| PATCH / DELETE | `/orgs/{org_id}/members/{membership_id}` | `members:manage` |
| GET / POST | `/orgs/{org_id}/invitations` · DELETE `/{id}` | `members:manage` |
| GET / POST | `/orgs/{org_id}/teams` · GET/PATCH/DELETE `/{id}` · POST/DELETE `/{id}/members[/{user_id}]` | `members:read` / `teams:manage` |
| GET / PUT | `/orgs/{org_id}/policies` | `org:read` / `org:update` (incident & alert policies) |

## Services & topology

| Method | Path | Permission |
|---|---|---|
| GET / POST | `/orgs/{org_id}/services` | `services:read` / `services:write` |
| GET / PATCH / DELETE | `/orgs/{org_id}/services/{id}` | |
| GET | `/orgs/{org_id}/services/{id}/health` | live golden signals |
| GET | `/orgs/{org_id}/services/{id}/blast-radius` | |
| GET | `/orgs/{org_id}/topology` | nodes + edges + health |
| GET | `/orgs/{org_id}/dependencies/changes` | dependency history |
| POST | `/orgs/{org_id}/dependencies` · DELETE `/{id}` | manual edges |
| POST | `/orgs/{org_id}/topology/discover` | trigger discovery now |

## Telemetry

| Method | Path | Body |
|---|---|---|
| GET | `/orgs/{org_id}/telemetry/catalog` | signal catalogue |
| POST | `/orgs/{org_id}/telemetry/metrics/query` | `MetricQuery` → series |
| POST | `/orgs/{org_id}/telemetry/logs/query` | `LogQuery` → redacted lines |
| POST | `/orgs/{org_id}/telemetry/traces/search` | `TraceQuery` → trace summaries |
| GET | `/orgs/{org_id}/telemetry/traces/{trace_id}` | span tree (waterfall) |
| GET | `/orgs/{org_id}/telemetry/status` | backend connectivity |

## Deployments

| Method | Path |
|---|---|
| GET / POST | `/orgs/{org_id}/deployments` |
| POST | `/webhooks/deployments/{integration_id}` (token) |

## Alerts

| Method | Path | Permission |
|---|---|---|
| GET | `/orgs/{org_id}/alerts` | `alerts:read` |
| GET | `/orgs/{org_id}/alerts/{id}` | |
| POST | `/orgs/{org_id}/alerts/{id}/acknowledge` · `/resolve` · `/suppress` | `alerts:manage` |
| POST | `/orgs/{org_id}/alerts` | manual/simulated alert (`alerts:manage`) |
| GET / POST | `/orgs/{org_id}/alert-rules` · GET/PATCH/DELETE `/{id}` | `alert_rules:write` |
| POST | `/orgs/{org_id}/alert-rules/{id}/preview` | evaluate now without firing |
| POST | `/webhooks/alertmanager/{integration_id}` · `/webhooks/alerts/{integration_id}` | token |

## Incidents

| Method | Path | Permission |
|---|---|---|
| GET / POST | `/orgs/{org_id}/incidents` | read / `incidents:write` |
| GET / PATCH | `/orgs/{org_id}/incidents/{id}` | |
| POST | `/…/incidents/{id}/status` | `incidents:write` (resolve/reopen/close need `incidents:command`) |
| POST | `/…/incidents/{id}/severity` · `/commander` · `/escalate` | `incidents:command` |
| POST | `/…/incidents/{id}/assign` · `/handover` | `incidents:write` |
| GET / POST | `/…/incidents/{id}/notes` · PATCH/DELETE `/notes/{note_id}` | |
| GET | `/…/incidents/{id}/timeline` | |
| GET / POST | `/…/incidents/{id}/evidence` · PATCH `/evidence/{ev_id}` | attach/pin |
| POST / GET | `/…/incidents/{id}/services` · DELETE `/{service_id}` | |
| GET | `/…/incidents/{id}/related` · POST `/related` | |
| POST | `/…/incidents/{id}/correlate` · GET `/correlation` | run / latest correlation |

## AI

| Method | Path |
|---|---|
| POST | `/orgs/{org_id}/incidents/{id}/ai/analyses` (`purpose`: summary, hypotheses, diagnostics, handover, timeline, gaps, chat) |
| GET | `/orgs/{org_id}/incidents/{id}/ai/analyses` · GET `/{analysis_id}` · POST `/{analysis_id}/feedback` |
| GET | `/orgs/{org_id}/ai/status` (provider configured? budget remaining) |

## Actions

| Method | Path |
|---|---|
| GET | `/orgs/{org_id}/actions/catalog` |
| GET / POST | `/orgs/{org_id}/actions` (filter by incident, status) |
| GET | `/orgs/{org_id}/actions/{id}` |
| POST | `/orgs/{org_id}/actions/{id}/approve` · `/reject` · `/execute` · `/cancel` |

## Postmortems & follow-ups

| Method | Path |
|---|---|
| GET | `/orgs/{org_id}/postmortems` |
| POST | `/orgs/{org_id}/incidents/{id}/postmortem` (`use_ai`: bool) |
| GET / PATCH | `/orgs/{org_id}/postmortems/{id}` |
| POST | `/…/postmortems/{id}/submit` · `/review` · `/publish` |
| GET | `/…/postmortems/{id}/export?format=markdown|json` |
| GET / POST | `/orgs/{org_id}/follow-ups` · PATCH/DELETE `/{id}` |

## Runbooks

| Method | Path |
|---|---|
| GET / POST | `/orgs/{org_id}/runbooks` (`?q=` full-text, `service_id`) |
| GET / PATCH / DELETE | `/orgs/{org_id}/runbooks/{id}` (PATCH creates a new version) |
| GET | `/orgs/{org_id}/runbooks/{id}/versions` · `/versions/{n}` |
| GET / POST | `/orgs/{org_id}/incidents/{id}/runbooks` (recommendations / link) |

## Evaluation

| Method | Path |
|---|---|
| GET | `/orgs/{org_id}/evaluation/datasets` · `/orgs/{org_id}/evaluation/metrics` (metric definitions) |
| GET / POST | `/orgs/{org_id}/evaluation/runs` (`{"dataset_version","scenario_ids","mode":"replay|live","include_ai"}`) |
| GET | `/orgs/{org_id}/evaluation/runs/{id}` · `/orgs/{org_id}/evaluation/runs/compare?base=&target=` |
| POST | `/orgs/{org_id}/evaluation/runs/{id}/cancel` |

## Administration

| Method | Path |
|---|---|
| GET / POST | `/orgs/{org_id}/api-keys` · DELETE `/{id}` |
| GET / POST | `/orgs/{org_id}/integrations` · GET/PATCH/DELETE `/{id}` · POST `/{id}/test` · POST `/{id}/rotate-webhook-token` |
| GET | `/orgs/{org_id}/integrations/effective` (where telemetry / LLM / sandbox resolve from) |
| GET | `/orgs/{org_id}/audit-events` (filters: actor, action, resource, date range) |
| GET / PUT | `/orgs/{org_id}/retention` |
| GET / PUT | `/orgs/{org_id}/quotas` (PUT: Owner only; plan limits) |
| GET | `/orgs/{org_id}/usage` |
| GET / PUT | `/orgs/{org_id}/feature-flags` |
| GET / POST | `/orgs/{org_id}/exports` · GET `/{id}/download` |
| GET | `/orgs/{org_id}/notifications` · POST `/read` |
| GET | `/orgs/{org_id}/overview` (dashboard aggregate) |
