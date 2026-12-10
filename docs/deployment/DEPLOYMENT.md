# Production deployment (single host)

The supported production shape is **one Linux host** running Docker Compose:

- `docker-compose.yml`, the full stack;
- `docker-compose.prod.yml`, an overlay for production settings and secrets;
- Caddy for TLS.

[AWS.md](AWS.md) provisions such a host with Terraform. The same steps work on any VM that has Docker Engine
and the Compose v2 plugin.

```mermaid
flowchart LR
  U[Browser] -- HTTPS 443 --> C[Caddy]
  C -- HTTP --> F[frontend :3000<br/>Next.js + /api proxy]
  F -- HTTP --> A[api :8000]
  A --> PG[(Postgres 16<br/>RLS)]
  A --> R[(Redis)]
  W1[worker-core<br/>detection, correlation, actions] --> PG
  W2[worker-ai<br/>ai] --> LLM[(LLM provider)]
  W3[worker-maintenance<br/>maintenance, evaluation] --> PG
  B[beat] --> R
  R --> W1 & W2 & W3
  A & W1 --> P[Prometheus] & L[Loki] & T[Tempo]
  AM[Alertmanager] -- webhook --> A
  D[demo services + loadgen] --> OT[OTel collector] --> P & L & T
```

Only Caddy publishes ports (80 and 443). Every other container is either on the private Compose network or bound
to `127.0.0.1`.

## 1. Host requirements

- 2 vCPU and 8 GiB RAM minimum for the full stack, including the demo shop and observability. Use 4 vCPU and
  16 GiB for comfortable image builds. Add 4 GiB of swap.
- 40 GiB or more of disk (images, Postgres, Prometheus/Loki/Tempo retention).
- Docker Engine 24 or later with Compose v2, and `git`.
- A DNS name whose A record points at the host. Inbound 80/443 open, outbound internet allowed (images,
  Let's Encrypt, LLM provider).

## 2. Configure

```bash
git clone <repo-url> sentinel && cd sentinel
scripts/generate-secrets.sh > .env.production
chmod 600 .env.production
```

Append the non-secret values to `.env.production`. Quote values that contain spaces:

```bash
SENTINEL_DOMAIN='sentinel.example.com'
ACME_EMAIL='ops@example.com'
# Optional: AI (see docs/ai/AI_PROVIDERS.md)
SENTINEL_LLM_PROVIDER='anthropic'
SENTINEL_LLM_MODEL='<model id>'
SENTINEL_LLM_API_KEY='<key>'
# Optional: real e-mail delivery (otherwise mail is captured by Mailpit on 127.0.0.1:8025)
SENTINEL_SMTP_HOST='smtp.example.com'
SENTINEL_SMTP_PORT='587'
SENTINEL_SMTP_USERNAME='...'
SENTINEL_SMTP_PASSWORD='...'
SENTINEL_SMTP_STARTTLS='true'
SENTINEL_SMTP_FROM='SENTINEL <no-reply@example.com>'
SENTINEL_REQUIRE_EMAIL_VERIFICATION='true'
```

Every variable is listed in [ENVIRONMENT.md](../reference/ENVIRONMENT.md). If a required secret is missing, the
overlay refuses to start.

## 3. Start

```bash
scripts/prod-up.sh .env.production
```

The script:

1. renders `infra/observability/alertmanager/alertmanager.prod.yml` with the real Alertmanager webhook token
   (this file is gitignored);
2. validates the merged Compose config;
3. runs `docker compose … up -d --build`, then waits until `api`, `frontend` and `caddy` report healthy.

That last step brings services up in order:

- Postgres starts and creates the least-privilege `sentinel_app` role on first boot.
- `migrate` runs `alembic upgrade head` and `seed-demo`.
- The API, workers, beat and frontend start.
- Caddy obtains a certificate.

Sign in at `https://<domain>`, either with the demo owner (`SENTINEL_DEMO_ADMIN_EMAIL` and
`SENTINEL_DEMO_ADMIN_PASSWORD`) or by registering a new account.

`SENTINEL_ENV=production` enforces three settings at start-up: a strong JWT secret, encryption keys, and secure
cookies.

## 4. Upgrade

```bash
git fetch --tags && git checkout <new tag>
scripts/backup-db.sh --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml
scripts/prod-up.sh .env.production
```

Migrations run automatically in the `migrate` one-shot service before the API and workers start. Alembic
revisions are additive. For a rollback, restore the backup **and** check out the previous tag, because
down-migrations are not part of the release process.

## 5. Without the demo environment

The demo shop (`api-gateway`, `user-service`, …, `chaos-controller`, `loadgen`, `demo-db`, `demo-redis`) only
exists to generate telemetry and incidents. For a deployment that monitors your own systems:

```bash
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d --build \
  caddy frontend api worker-core worker-ai worker-maintenance beat postgres redis mailpit \
  prometheus loki tempo otel-collector alertmanager grafana
```

Then point the organisation's Prometheus, Loki and Tempo integrations at your own back-ends, or at the bundled
ones after you add scrape targets. Sandbox-mode actions need a sandbox controller; without one, actions can only
run in `read_only` or `simulate` mode. `seed-demo` still creates the demo organisation, which you can delete
from Settings → Danger zone.

## 6. Production checklist

Work through [SECURITY_CHECKLIST.md](../security/SECURITY_CHECKLIST.md) before exposing the host, and see
[OPERATIONS.md](../operations/OPERATIONS.md) for backups, monitoring and incident procedures.
