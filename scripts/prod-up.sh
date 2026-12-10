#!/usr/bin/env bash
# Start (or update) the single-host production stack.
# Usage: scripts/prod-up.sh [env-file]   (default: .env.production)
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE="${1:-.env.production}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (see docs/deployment/DEPLOYMENT.md)" >&2; exit 1; }
set -a; . "./$ENV_FILE"; set +a
: "${SENTINEL_DEMO_ALERTMANAGER_TOKEN:?not set in $ENV_FILE}"

# Alertmanager cannot read environment variables, so render its config with the real token.
umask 022
sed "s|credentials: demo-alertmanager-token-change-me|credentials: ${SENTINEL_DEMO_ALERTMANAGER_TOKEN}|" \
  infra/observability/alertmanager/alertmanager.yml > infra/observability/alertmanager/alertmanager.prod.yml
grep -q "demo-alertmanager-token-change-me" infra/observability/alertmanager/alertmanager.prod.yml && {
  echo "failed to render alertmanager.prod.yml" >&2; exit 1; }

compose=(docker compose --env-file "$ENV_FILE" -f docker-compose.yml -f docker-compose.prod.yml)
"${compose[@]}" config -q
"${compose[@]}" up -d --build
# Wait only on long-running services: one-shot containers (migrate, volume-init) exit by design.
"${compose[@]}" up -d --wait api frontend caddy
"${compose[@]}" ps
