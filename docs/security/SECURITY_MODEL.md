# SENTINEL — Security Model, RBAC and Threat Model

## 1. Authentication

| Mechanism | Design |
|---|---|
| Passwords | Argon2id (`argon2-cffi` defaults: t=3, m=64 MiB, p=4); min length 12; checked against a common-password list |
| Access token | JWT (HS256, `SENTINEL_JWT_SECRET`), 15 min TTL, claims `sub`, `sid` (session id), `type=access`, `iat`, `exp`, `jti`; delivered as `sentinel_access` httpOnly, Secure (in prod), SameSite=Lax cookie |
| Refresh token | 256-bit random, stored **hashed** (SHA-256) in `user_sessions`; 14 day TTL; rotated on every refresh; re-use of a rotated token revokes the session (theft detection) |
| CSRF | Double-submit: non-httpOnly `sentinel_csrf` cookie must equal the `X-CSRF-Token` header for every unsafe method authenticated by cookie |
| API keys | `snl_<prefix>_<secret>`; only the SHA-256 hash is stored; bound to one org and one role (never Owner); optional expiry; `last_used_at` tracked; sent as `Authorization: Bearer` (CSRF exempt) |
| Email verification / password reset | Single-use random tokens, stored hashed, 24 h / 1 h TTL; password reset revokes all sessions |
| Brute force | Per-IP and per-account Redis rate limits on login; account lock for 15 min after 10 consecutive failures |
| Webhooks | Per-integration random token (hash stored) in `Authorization: Bearer` or `X-Sentinel-Token`; constant-time comparison |

## 2. Tenant isolation

1. **API layer** — all tenant routes are `/api/v1/orgs/{org_id}/…`. The `TenantContext` dependency loads the
   caller's membership (or the API key's bound org) and rejects with 404 if none exists (no existence leak).
2. **Service layer** — repositories only use `tenant_select(Model, ctx)` / `get_owned(Model, id, ctx)` helpers
   that add `org_id = ctx.org_id`. Foreign IDs in request bodies (e.g. `service_id`, `owner_id`) are validated
   to belong to the same org.
3. **Database layer** — PostgreSQL RLS (`ENABLE` + `FORCE`) on every tenant table:
   `USING (org_id = current_setting('app.org_id', true)::uuid OR current_setting('app.bypass_rls', true) = 'on')`.
   A SQLAlchemy `after_begin` hook issues `set_config('app.org_id', …, true)` for each transaction from
   `session.info`. Cross-tenant system jobs (detection fan-out, retention) explicitly set the bypass flag.
4. **Telemetry layer** — users cannot submit raw PromQL/LogQL/TraceQL. Structured queries are compiled
   server-side and always include the org's tenant selector (`sentinel_tenant="<value>"` configured on the
   org's telemetry integration) and are restricted to services registered in that org.
5. **Caches and rate limits** — Redis keys are prefixed with the org ID.

**Deliberate RLS exemptions.** `memberships` and `invitations` carry `org_id` but have no RLS policy. They
are read *before* a tenant is bound — to resolve which orgs a user belongs to, and to look up an invitation by
its token hash — so an org-scoped policy would make that lookup impossible. Every access path filters on
`user_id` or the token hash plus `org_id` in the repository code, and the API returns 404 for foreign ids
(covered by `tests/integration/test_security.py::test_foreign_ids_and_orgs_are_not_found`).

## 3. Roles and permissions

Permissions are checked in the backend with `require_permission(...)`; the frontend only hides controls.

| Permission | Owner | Admin | Incident Commander | SRE Engineer | Engineer | Observer |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `org:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `org:update` (settings, policies) | ✓ | ✓ | | | | |
| `org:delete` | ✓ | | | | | |
| `members:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `members:manage` (invite, change role, remove) | ✓ | ✓ | | | | |
| `teams:manage` | ✓ | ✓ | | | | |
| `services:read` / `telemetry:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `services:write` | ✓ | ✓ | | ✓ | | |
| `deployments:write` | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `alerts:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `alerts:manage` (ack, resolve, silence) | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `alert_rules:write` | ✓ | ✓ | ✓ | ✓ | | |
| `incidents:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `incidents:write` (create, notes, evidence, status) | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `incidents:command` (severity, commander, escalate, close) | ✓ | ✓ | ✓ | ✓ | | |
| `ai:invoke` | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `actions:propose` / `actions:run_diagnostic` | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `actions:approve` (remediation) | ✓ | ✓ | ✓ | ✓ | | |
| `postmortems:write` | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `postmortems:approve` | ✓ | ✓ | ✓ | | | |
| `runbooks:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `runbooks:write` | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `evaluation:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `evaluation:run` | ✓ | ✓ | | ✓ | | |
| `audit:read` | ✓ | ✓ | | | | |
| `integrations:manage` / `api_keys:manage` | ✓ | ✓ | | | | |
| `usage:read` | ✓ | ✓ | ✓ | | | |
| `data:export` | ✓ | ✓ | | | | |

Additional rules enforced in services:

- Only an Owner can grant/revoke the Owner role; the last Owner cannot be removed or demoted.
- Admins cannot modify Owners.
- **Four-eyes:** a remediation action cannot be approved by its proposer (unless the org policy
  `allow_self_approval` is enabled by an Owner). AI-proposed actions always need a human approver.
- Team-restricted runbooks are visible only to members of the listed teams, Owners and Admins.
- Raw (unredacted) log fields are never stored; Observers see the same redacted content as everyone else.

## 4. Secrets and sensitive data

- Integration credentials (LLM API keys, telemetry basic-auth, webhook signing secrets) are encrypted with
  Fernet (`SENTINEL_ENCRYPTION_KEY`, supports a comma-separated list for key rotation: first key encrypts, all
  keys decrypt). They are write-only through the API (responses show `has_secret: true`).
- Telemetry redaction (`app/core/redaction.py`) masks: emails, card numbers (Luhn-checked), bearer tokens,
  JWTs, AWS keys, private keys, password/secret/token/api_key key–value pairs, IPv4 addresses (last octet),
  and phone numbers. Applied when evidence snapshots are stored and again before any LLM call.
- Application logs never contain passwords, tokens or secrets (structlog processor drops known keys).

## 4a. Outbound requests (SSRF)

Org admins supply URLs (Prometheus, Loki, Tempo, Grafana, sandbox controller, LLM base URL). They are checked
twice (`app/core/http.py`):

- **At save time** — schemas use `SafeUrl`, which runs `validate_outbound_url`: http/https only, no
  credentials in the URL, and the host may not be a cloud metadata name or address (`169.254.169.254`,
  `fd00:ec2::254`, `100.100.100.200`, `metadata.google.internal`, …), link-local, multicast, unspecified or
  reserved. Private and loopback addresses stay allowed because self-hosted telemetry normally lives on a
  private network. `SENTINEL_OUTBOUND_ALLOWED_HOSTS`, when set, restricts hosts to that list.
- **At use time** — `ensure_safe_target` repeats the check and also resolves the hostname, refusing it if any
  resolved address is blocked. Telemetry adapters turn a refusal into a `target_not_allowed` gap, which the
  correlation engine records rather than failing.

Known limitation: the DNS check and the request resolve the name separately, so a DNS-rebinding server could
answer differently between the two. Pin an allow-list in production to close that gap.

## 4b. Audit log integrity

`audit_events` is append-only for the application. Migration `0003` revokes `UPDATE` from the app role and
adds a `BEFORE UPDATE` trigger that raises for every role, including the owner. `DELETE` stays possible for the
retention job and for org purge; the retention window is documented in `docs/operations/DATA_RETENTION.md`.

## 5. Threat model (STRIDE)

| # | Threat | Vector | Mitigation |
|---|---|---|---|
| S1 | Spoofing a user | Credential stuffing | Argon2id, lockout, rate limits, session revocation, email verification |
| S2 | Spoofed webhook alerts/deployments | Unauthenticated POST | Per-integration tokens, constant-time compare, payload schema validation, audit |
| T1 | Tampering with incident record | Direct API misuse | RBAC, state machine validation, append-only audit trail enforced in the database (§4b), append-only timeline |
| T2 | Prompt injection via logs | Attacker-controlled log lines instruct the model | Logs passed as delimited data, injection heuristics flag evidence, model cannot execute anything, output schema + evidence validation, actions need human approval |
| R1 | Repudiation of approvals | "I never approved that" | Audit events with actor, IP, user agent, request ID; approvals stored on action records |
| I1 | Cross-tenant data leak | IDOR, forgotten filter | Path-scoped membership checks, scoped repositories, RLS, 404 on foreign IDs |
| I2 | Secret leakage to LLM provider | Logs contain tokens/PII | Redaction before storage and before LLM; field allow-list in prompts; truncation |
| I3 | Telemetry query abuse | Unbounded queries | Structured specs, max range/results per quota, timeouts, caching, rate limits |
| D1 | DoS via expensive endpoints | Correlation/AI spam | Rate limits per user/key/org, Celery queue isolation, per-org AI budgets, task time limits |
| E1 | Privilege escalation | Role change by non-owner | Owner-only owner grants; last-owner protection; API keys cannot be Owner |
| E2 | Model-driven remediation | AI "decides" to restart service | AI has no tools that execute; action proposals require approval; remediation is simulate/sandbox only; sandbox requires `is_sandbox` service and sandbox integration |
| E3 | SSRF via health URLs / integrations | User-supplied URLs | URL validation at save and use time, including DNS resolution, blocks metadata/link-local targets (§4a); diagnostics only call registered service health URLs; optional allow-list of hosts (`SENTINEL_OUTBOUND_ALLOWED_HOSTS`); no redirects followed |

## 6. Container and supply-chain defaults

- Images run as a non-root user, minimal base (`python:3.12-slim`, `node:22-alpine`), no build tools in final
  stages, healthchecks defined, read-only root filesystem where possible in Terraform task definitions.
- Dependencies pinned (`uv.lock`, `package-lock.json`); CI runs `pip-audit`, `npm audit`, `bandit`, Trivy
  filesystem scan and gitleaks.
