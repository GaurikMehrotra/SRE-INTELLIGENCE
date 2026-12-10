from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from conftest import prepare_database


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    prepare_database()


@pytest_asyncio.fixture(scope="session")
async def app():
    from app.main import create_app

    application = create_app()
    yield application
    from app.core.db import dispose_engine
    from app.core.redis import close_redis

    await close_redis()
    await dispose_engine()


@pytest_asyncio.fixture(autouse=True)
async def _flush_rate_limits() -> None:
    from app.core.redis import get_redis

    await get_redis().flushdb()


class Client:
    """Thin wrapper adding the CSRF header automatically."""

    def __init__(self, inner: httpx.AsyncClient):
        self.http = inner

    def _h(self) -> dict[str, str]:
        token = self.http.cookies.get("sentinel_csrf")
        return {"X-CSRF-Token": token} if token else {}

    async def get(self, url: str, **kw):
        return await self.http.get(url, **kw)

    async def post(self, url: str, json=None, **kw):
        return await self.http.post(url, json=json, headers={**self._h(), **kw.pop("headers", {})}, **kw)

    async def patch(self, url: str, json=None, **kw):
        return await self.http.patch(url, json=json, headers={**self._h(), **kw.pop("headers", {})}, **kw)

    async def put(self, url: str, json=None, **kw):
        return await self.http.put(url, json=json, headers={**self._h(), **kw.pop("headers", {})}, **kw)

    async def delete(self, url: str, **kw):
        return await self.http.delete(url, headers={**self._h(), **kw.pop("headers", {})}, **kw)


@pytest_asyncio.fixture
async def client_factory(app) -> AsyncIterator:
    clients: list[httpx.AsyncClient] = []

    async def make() -> Client:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
        clients.append(c)
        return Client(c)

    yield make
    for c in clients:
        await c.aclose()


async def register(client: Client, name: str = "Test User") -> dict:
    email = f"user-{uuid.uuid4().hex[:10]}@example.com"
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-very-strong-passphrase", "full_name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def create_org(client: Client, name: str = "Acme") -> dict:
    r = await client.post("/api/v1/orgs", json={"name": f"{name} {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 201, r.text
    return r.json()


def pytest_collection_modifyitems(items):
    """Run every integration test on the session event loop shared with the app / DB pool."""
    session_loop = pytest.mark.asyncio(loop_scope="session")
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(session_loop, append=False)
