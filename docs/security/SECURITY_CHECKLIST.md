# Security and configuration checklist

Work through this list before exposing a SENTINEL deployment. The design itself (authentication, RLS tenancy,
RBAC, threat model) is described in [SECURITY_MODEL.md](SECURITY_MODEL.md) and [AI_SAFETY.md](../ai/AI_SAFETY.md).

## Secrets

- [ ] All secrets come from `scripts/generate-secrets.sh` or Terraform/SSM. None are copied from
  `.env.example` or the Compose defaults. The production overlay refuses to start without them.
- [ ] `.env`, `.env.production`, `*.tfvars`, `alertmanager.prod.yml` and `backups/` are not committed (they are
  gitignored). CI runs gitleaks on the full history.
- [ ] `SENTINEL_ENCRYPTION_KEYS` is backed up separately from database backups. Without it, the integration
  secrets in a restore cannot be decrypted.
- [ ] Terraform state lives in an encrypted, access-controlled backend, because it contains the generated secrets.
- [ ] The LLM API key and SMTP password are passed via `TF_VAR_*` or the env file, never via a committed tfvars file.

## Transport and exposure

- [ ] Only ports 80 and 443 (Caddy) are reachable from outside. Postgres, Redis, the API (:8000), Grafana,
  Prometheus, Loki, Tempo, Mailpit and the demo services are bound to loopback or the Compose network.
- [ ] `SENTINEL_ENV=production`. This enforces `SENTINEL_COOKIE_SECURE=true`, a JWT secret of at least 32
  characters, and encryption keys.
- [ ] HSTS is served by Caddy. `SENTINEL_FRONTEND_URL` and `SENTINEL_CORS_ORIGINS` are the `https://` origin.
- [ ] `SENTINEL_EXPOSE_API_DOCS=false` in production (the overlay default), unless you want public API docs.
- [ ] Grafana anonymous access is off (the overlay does this) and `GRAFANA_ADMIN_PASSWORD` is set.
- [ ] The frontend sits behind a proxy that **overwrites** `X-Forwarded-For` (Caddy does this for untrusted
  clients). The API uses the first `X-Forwarded-For` entry for per-IP rate limits and audit IPs, so exposing the
  frontend directly would let clients spoof it.
- [ ] The API's `/metrics` endpoint is not routed publicly; Caddy only proxies the frontend.

## Identity and access

- [ ] `SENTINEL_REQUIRE_EMAIL_VERIFICATION=true` with a real SMTP relay, if strangers can sign up.
- [ ] The demo owner (`SENTINEL_DEMO_ADMIN_EMAIL`) has a strong password, or the demo organisation is deleted.
- [ ] Rate limits fit your audience. Use `SENTINEL_RATE_LIMIT_REGISTER_PER_IP=1000` only on e2e test stacks.
- [ ] Organisation owners review members, roles and API keys (Members, Integrations → API keys). Every change
  appears in the Audit log.

## Outbound calls and AI

- [ ] Set `SENTINEL_OUTBOUND_ALLOWED_HOSTS` to the telemetry, webhook and LLM hosts you actually use. Metadata and
  link-local addresses are always refused.
- [ ] Choose an LLM provider deliberately: what leaves the network is the redacted evidence pack (see
  [AI_PROVIDERS.md](../ai/AI_PROVIDERS.md#5-data-sent-to-the-provider)). Use `none` or a self-hosted
  `openai_compatible` model if that is not acceptable.
- [ ] Per-organisation AI token and USD budgets are set (Settings → Quotas).
- [ ] Remediation stays sandbox-only. Real changes run only against services flagged `is_sandbox`, with the
  `sandbox_remediation` flag on and a second approver; everything else is simulated. Do not point
  the sandbox controller at production systems.

## Data protection

- [ ] Retention days per organisation (Settings → Retention) and telemetry retention match your policy.
- [ ] Logical backups are scheduled and copied off the host; a restore has been tested.
- [ ] Database connections use the non-owner `sentinel_app` role (RLS applies), never the schema owner. The
  `migrate` service is the only one using `SENTINEL_MIGRATION_DATABASE_URL`.

## Supply chain and host

- [ ] Images are built from pinned base images and lockfiles (`uv.lock`, `package-lock.json`). CI runs
  pip-audit, npm audit, Trivy and bandit.
- [ ] The host gets OS security updates (`unattended-upgrades` on Ubuntu). It has no SSH; access is via SSM
  Session Manager.
- [ ] SENTINEL's own containers (API, workers, frontend, demo services) run as non-root with `no-new-privileges` and
  `cap_drop: ALL`. Caddy also has `cap_drop: ALL` and adds back only
  `NET_BIND_SERVICE`.

## Verification still owed (not performed during handover)

A penetration test, a dynamic security scan, a load test, and a full end-to-end Playwright run against the
production build have **not** been carried out. Schedule them before handling real customer data.
