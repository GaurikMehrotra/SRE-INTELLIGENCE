"""Test configuration.

Unit tests need nothing external. Integration tests (``-m integration``) need PostgreSQL 16 and Redis:

    SENTINEL_TEST_ADMIN_DSN=postgresql://sentinel:sentinel@localhost:5432/postgres   (superuser/owner)
    SENTINEL_TEST_APP_USER=sentinel_app SENTINEL_TEST_APP_PASSWORD=sentinel_app
    SENTINEL_REDIS_URL=redis://localhost:6379/15

A fresh ``sentinel_test`` database is created and migrated once per session; the API under test connects as
the non-superuser application role so row-level security is exercised.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ADMIN_DSN = os.environ.get(
    "SENTINEL_TEST_ADMIN_DSN", "postgresql://sentinel:sentinel@localhost:5432/postgres"
)
APP_USER = os.environ.get("SENTINEL_TEST_APP_USER", "sentinel_app")
APP_PASSWORD = os.environ.get("SENTINEL_TEST_APP_PASSWORD", "sentinel_app")
TEST_DB = os.environ.get("SENTINEL_TEST_DB", "sentinel_test")
_host = ADMIN_DSN.split("@", 1)[1].rsplit("/", 1)[0]
_owner = ADMIN_DSN.split("://", 1)[1].split("@", 1)[0]

os.environ.setdefault("SENTINEL_ENV", "test")
os.environ["SENTINEL_DATABASE_URL"] = f"postgresql+asyncpg://{APP_USER}:{APP_PASSWORD}@{_host}/{TEST_DB}"
os.environ["SENTINEL_MIGRATION_DATABASE_URL"] = f"postgresql+asyncpg://{_owner}@{_host}/{TEST_DB}"
os.environ.setdefault("SENTINEL_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("SENTINEL_CELERY_BROKER_URL", "memory://")
os.environ.setdefault("SENTINEL_CELERY_RESULT_BACKEND", "cache+memory://")
os.environ.setdefault("SENTINEL_LOG_JSON", "false")
os.environ.setdefault("SENTINEL_LOG_LEVEL", "WARNING")
os.environ.setdefault("SENTINEL_LLM_PROVIDER", "none")
os.environ.setdefault("SENTINEL_PROMETHEUS_URL", "http://prometheus.test")
os.environ.setdefault("SENTINEL_LOKI_URL", "http://loki.test")
os.environ.setdefault("SENTINEL_TEMPO_URL", "http://tempo.test")
os.environ.setdefault("SENTINEL_TELEMETRY_RETRIES", "0")

_prepared = False


def prepare_database() -> None:
    """Create and migrate the test database once per process."""
    global _prepared
    if _prepared:
        return
    import db_setup  # noqa: F401  (creates + migrates the database on import)

    _prepared = True


def pytest_configure(config):
    sys.path.insert(0, str(Path(__file__).parent))
