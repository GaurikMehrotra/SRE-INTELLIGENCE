#!/usr/bin/env bash
# Print freshly generated secret values for a production env file.
# Usage: scripts/generate-secrets.sh >> .env.production   (then fill in the non-secret values)
set -euo pipefail
rand() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }
cat <<OUT
POSTGRES_PASSWORD=$(rand 24)
SENTINEL_APP_DB_PASSWORD=$(rand 24)
SENTINEL_JWT_SECRET=$(rand 48)
SENTINEL_ENCRYPTION_KEYS=$(fernet)
SENTINEL_SANDBOX_CONTROLLER_TOKEN=$(rand 32)
SENTINEL_DEMO_ALERTMANAGER_TOKEN=$(rand 32)
SENTINEL_DEMO_DEPLOY_TOKEN=$(rand 32)
SENTINEL_DEMO_ADMIN_PASSWORD=$(rand 18)
GRAFANA_ADMIN_PASSWORD=$(rand 18)
OUT
