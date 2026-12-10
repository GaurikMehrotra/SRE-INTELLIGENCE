#!/usr/bin/env bash
# Restore a dump made by backup-db.sh. DESTRUCTIVE: replaces the current database contents.
# Stop writers first:  docker compose stop api worker-core worker-ai worker-maintenance beat
# Usage: scripts/restore-db.sh backups/sentinel-....dump [compose args...]
set -euo pipefail
cd "$(dirname "$0")/.."
dump="${1:?usage: restore-db.sh <dump> [compose args...]}"; shift
read -r -p "Restore $dump over the current database? Type 'restore' to continue: " ok
[ "$ok" = "restore" ] || { echo "aborted"; exit 1; }
docker compose "$@" exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$dump"
echo "restored; start the application services again with docker compose up -d"
