#!/usr/bin/env bash
# Logical backup of the SENTINEL database to backups/sentinel-<UTC timestamp>.dump (custom format).
# Usage: scripts/backup-db.sh [compose args...]   e.g. scripts/backup-db.sh --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
out="backups/sentinel-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose "$@" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$out"
echo "wrote $out ($(du -h "$out" | cut -f1))"
