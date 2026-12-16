# Handover: status, verification and known limitations

This document records what was built, **what was actually verified and how**, and what remains open. "Verified"
below means the check was executed and observed to pass in the build environment. Anything not executed says so.

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Requirements, architecture, data model, API, security, AI-safety design | Done (docs in `docs/`) |
| 1–2 | Foundations, auth, organisations, RBAC, RLS | Done |
| 3–5 | Demo environment, telemetry adapters, service registry and topology | Done |
| 6–8 | Alerting, detection, incidents, correlation | Done |
| 9–11 | AI assistant, governed actions, postmortems, runbooks | Done |
| 12–13 | Evaluation harness, SaaS governance | Done |
| 14 | Web console: every screen on real APIs, Playwright critical journeys | Done; see limitations |
| 15 | Documentation, production overlay, Terraform, CI gates, handover | Done; see limitations |

## Screens (frontend `src/app`)

| Area | Routes |
|---|---|
| Auth | `/login`, `/register`, `/forgot-password`, `/reset-password`, `/verify-email`, `/accept-invite`, `/onboarding`, `/account` |
| Operate | `overview`, `incidents`, `incidents/[id]` (tabs: overview, timeline & notes, correlation, evidence, AI assistant, actions, runbooks & similar), `alerts`, `actions`, `actions/[id]`, `assistant` |
| Observe | `services`, `services/[id]`, `topology`, `metrics`, `logs`, `traces`, `traces/[traceId]` (waterfall) |
| Learn | `postmortems`, `postmortems/[id]`, `follow-ups`, `runbooks`, `runbooks/[id]`, `alert-rules`, `evaluation`, `evaluation/[runId]`, `evaluation/compare` |
| Administer | `settings` (general, policies, retention, quotas, flags, exports, danger zone), `members` (members, invitations, teams), `integrations` (integrations, API keys), `usage`, `audit` |

All org routes live under `/o/[orgId]/`. Every screen calls the typed API client generated from the backend's
OpenAPI schema. Neither the frontend nor the API returns mock or placeholder data.

## Verification performed

> The table below is from the Phase 15 handover. Phases 16–22 re-ran and extended every check (108 backend
> tests, 12 Playwright tests, an integration run against real Prometheus, Alertmanager, Loki, Tempo and an
> OpenTelemetry Collector, performance measurements, and 16 fixed defects). The current results are in
> [qa/QA_REPORT.md](qa/QA_REPORT.md).

| Check | Result |
|---|---|
| Backend `ruff`, `ruff format --check`, `mypy app` (strict) | pass |
| Backend `pytest` (real Postgres 16 with RLS, real Redis) | **67 passed** |
| `alembic upgrade head` on an empty DB; `alembic check` | pass (no model changes since) |
| `bandit -r app -ll` | 0 issues |
| Evaluation replay (`evaluate-replay --dataset v1`) | 15 / 16 scenarios pass (0.94). `user-memory` fails; see limitations |
| Frontend `eslint --max-warnings=0`, `tsc --noEmit`, `next build` | pass |
| Frontend ↔ backend contract | `frontend/openapi.json` is identical to the backend's live schema (123 paths, 165 operations); types regenerated with no diff |
| Settings ↔ docs | every backend setting is documented, and Compose passes no unknown `SENTINEL_*` names (`scripts/check_env_docs.py`) |
| Celery | 12 tasks registered; every beat entry and every `send_task` name resolves; every task routes to a queue consumed by a Compose worker |
| Runtime smoke (local API + `next start`, no Docker) | register → onboarding → seed through the API → all 38 org routes plus `/account` render with no page errors or console errors; logout works; light and dark themes checked; 390 px mobile layout checked on overview |
| Playwright specs (`auth`, `incident`, `alert-rules`, `tenancy`) | the final version of each spec was run against that local stack (not the Docker stack): 5 / 5 tests passed |
| Compose files | `docker compose config` is valid for the base and production overlay; the overlay **refuses to start** when any required secret is missing |
| Terraform | `terraform fmt -check` passes; the user-data template renders to valid bash |
| Repository hygiene | no TODO/FIXME/debug statements; no debug endpoints (`/metrics` is the intentional Prometheus endpoint and is not proxied publicly); no secrets in tracked files (fake redaction-test fixtures are allow-listed for gitleaks) |

### Bugs found and fixed during the handover checks

- The backend crashed at start-up when `SENTINEL_CORS_ORIGINS` was given as plain text, as `.env.example` and
  Compose do. List settings are now parsed as CSV; a regression test was added.
- After sign-out, an in-flight request redirected `/login` to `/login?next=/login`, so the next sign-in landed back
  on the login page. Auth pages are no longer valid `next` targets.
- The telemetry explorers stacked frontend retries on top of backend retries, so an unreachable Loki or
  Prometheus showed a spinner for about 10 seconds. 502/503/504 responses are now final in the UI.
- The topology graph drew looping edges, its minimap was empty, and nodes could not be dragged.
- `SENTINEL_RATE_LIMIT_DEFAULT_PER_USER` was ignored. It is now the fallback API limit. Two settings that nothing
  read, `GRAFANA_URL` and `DEMO_GATEWAY_URL`, were removed, along with an unused frontend env var in Compose.
- `SENTINEL_PUBLIC_API_URL` was documented but not passed through by Compose.

## Not verified (performed by the owner after handover)

- **`docker compose up` was not run.** The build environment had a Docker CLI but no Docker daemon. CI now
  builds all three images. The Compose files are syntactically validated and the services were exercised as local
  processes, but the containerised stack, including the demo shop, Alertmanager webhook delivery and the Caddy
  TLS overlay, has not been started from these docs.
- `terraform init` / `validate` / `plan` / `apply` were not run (the provider registry was unreachable). CI runs
  `validate`. Nothing was provisioned in AWS.
- Real LLM providers were not called. The tests use fake providers; the HTTP adapters for Anthropic, OpenAI and
  OpenAI-compatible APIs are unit-level only.
- No soak or penetration testing and no cross-browser Playwright run (Chromium only). Single-process load
  measurements are in [qa/PERFORMANCE.md](qa/PERFORMANCE.md).
- Fault injection against the demo shop was run with native binaries, not the Compose stack; see
  [qa/INTEGRATION.md](qa/INTEGRATION.md). The evaluation module's live mode (`app/modules/evaluation/live.py`) was not run.

## Known limitations

1. **Evaluation:** in the `user-memory` replay scenario, the engine abstains because memory metrics are the only
   kind of evidence, while the dataset expects a diagnosis. Evidence precision and recall are 0 for that case.
   The CI gate is a 0.9 pass rate, so this one failure is tolerated.
2. **Playwright coverage** is limited to four critical journeys plus a layout and accessibility sweep of
   every page. Explorers, AI, actions and approvals,
   postmortems, evaluation and administration have backend tests and a manual smoke check, but no e2e specs.
3. **Grafana integration** only stores a URL for reference. SENTINEL does not generate dashboard deep links.
4. **Single-host deployment.** There is no high availability for Postgres or Redis. Exactly one `beat` instance
   must run. The scale-out path (ECS or Kubernetes with RDS and ElastiCache) is documented but not implemented.
5. **Key rotation:** there is no bulk re-encryption command. Retiring an old Fernet key means re-saving each
   integration secret.
6. AI analyses stay `pending` while no `ai` worker is running. They are processed once one starts; there is no
   timeout sweeper.
7. The production CSP still allows `'unsafe-inline'` scripts, which Next.js needs for inline bootstrap without
   nonces. Moving to a nonce-based CSP is a hardening follow-up.
8. Sandbox remediation is limited to the demo chaos controller's endpoints (rollback, restart, clear fault) by
   design. There are no real infrastructure integrations (Kubernetes, cloud APIs).
9. No licence file.

## Required external credentials

| Credential | Needed for | Required? |
|---|---|---|
| AWS account and IAM credentials | Terraform provisioning | Only for AWS deployment |
| DNS control for a domain (Route 53 zone optional) | TLS certificate via Let's Encrypt | Production |
| LLM API key (Anthropic, OpenAI, or a compatible endpoint) | AI assistant | Optional (`none` disables AI) |
| SMTP relay credentials | Real e-mail delivery and verification | Optional (Mailpit captures mail otherwise) |
| GitHub: `GITHUB_TOKEN` (provided automatically) | gitleaks in CI | Automatic |

All application secrets (JWT, Fernet keys, DB passwords, integration tokens) are generated by
`scripts/generate-secrets.sh` or Terraform. Nothing has to be obtained externally.

## Where to start

- Local run: [README.md](../README.md#quick-start-local-docker)
- Tests: [development/TESTING.md](development/TESTING.md)
- Production: [deployment/DEPLOYMENT.md](deployment/DEPLOYMENT.md)
- AWS: [deployment/AWS.md](deployment/AWS.md)
- Security checklist: [security/SECURITY_CHECKLIST.md](security/SECURITY_CHECKLIST.md)

Commit history on branch `archive/sentinel-platform` has one commit per phase group, followed by the handover
fixes; see `git log --oneline`.
