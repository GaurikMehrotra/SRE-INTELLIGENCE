"""Create/migrate the integration test database using asyncpg + alembic (no extra driver needed)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import asyncpg


async def _recreate(admin_dsn: str, db: str, app_user: str) -> None:
    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
            db,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{db}"')
        await conn.execute(f'CREATE DATABASE "{db}"')
        await conn.execute(f'GRANT CONNECT ON DATABASE "{db}" TO {app_user}')
    finally:
        await conn.close()
    db_dsn = admin_dsn.rsplit("/", 1)[0] + f"/{db}"
    conn = await asyncpg.connect(db_dsn)
    try:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS citext")
    finally:
        await conn.close()


def setup() -> None:
    from conftest import ADMIN_DSN, APP_USER, TEST_DB

    asyncio.run(_recreate(ADMIN_DSN, TEST_DB, APP_USER))
    backend = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend,
        check=True,
        env={**os.environ, "PYTHONPATH": str(backend)},
    )


setup()
