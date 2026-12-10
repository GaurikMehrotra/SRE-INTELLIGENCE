"""`python -m app.cli seed-demo` provisions a usable demo tenant and is safe to run repeatedly."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app import cli
from app.core.config import get_settings
from app.core.db import session_scope
from app.modules.admin.models import Integration
from app.modules.orgs.models import Organization
from app.modules.services.models import Service, ServiceDependency

DEMO_APP = Path(__file__).resolve().parents[3] / "demo" / "sentinel_demo" / "app.py"


@pytest.fixture
def seed_settings(monkeypatch: pytest.MonkeyPatch):
    s = get_settings().model_copy(
        update={
            "demo_admin_password": SecretStr("seed-test-password-123"),
            "demo_admin_email": "seed-admin@sentinel.test",
        }
    )
    monkeypatch.setattr(cli, "get_settings", lambda: s)
    return s


async def _counts(org_id) -> tuple[int, int, int]:
    async with session_scope(org_id=org_id) as db:
        svcs = await db.scalar(select(func.count()).select_from(Service))
        edges = await db.scalar(select(func.count()).select_from(ServiceDependency))
        integs = await db.scalar(select(func.count()).select_from(Integration))
    return svcs or 0, edges or 0, integs or 0


async def test_seed_demo_is_idempotent_and_matches_demo_services(seed_settings) -> None:
    await cli.seed_demo()
    async with session_scope(bypass_rls=True) as db:
        org = (await db.execute(select(Organization).where(Organization.slug == "demo"))).scalar_one()
    first = await _counts(org.id)
    assert first == (len(cli.SERVICES), len(cli.EDGES), 5)

    await cli.seed_demo()
    assert await _counts(org.id) == first

    # Health URLs must point at the route the demo services actually serve.
    demo_routes = set(re.findall(r'@app\.get\("(/[a-z]+)"\)', DEMO_APP.read_text()))
    async with session_scope(org_id=org.id) as db:
        urls = [u for u in (await db.execute(select(Service.health_url))).scalars() if u]
    assert urls, "application services must have a health URL"
    for url in urls:
        path = "/" + url.split("/", 3)[3]
        assert path in demo_routes, f"{url} is not served by the demo app"
