#!/bin/sh
# Creates the least-privilege application role used by the API and workers.
# The schema owner (POSTGRES_USER) runs migrations; RLS policies apply to the application role.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${SENTINEL_APP_DB_USER:-sentinel_app}') THEN
    CREATE ROLE ${SENTINEL_APP_DB_USER:-sentinel_app} LOGIN PASSWORD '${SENTINEL_APP_DB_PASSWORD:-sentinel_app}'
      NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END
\$\$;
GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO ${SENTINEL_APP_DB_USER:-sentinel_app};
CREATE EXTENSION IF NOT EXISTS citext;
SQL
