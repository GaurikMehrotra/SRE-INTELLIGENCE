"""User search terms are matched literally: LIKE wildcards in ``q`` do not widen the match."""

from __future__ import annotations

from tests.integration.conftest import create_org, register


async def test_percent_and_underscore_are_literal_in_search(client_factory) -> None:
    c = await client_factory()
    await register(c)
    org = await create_org(c)
    base = f"/api/v1/orgs/{org['id']}"
    for title in ("Disk at 100% on db-1", "Latency spike on checkout"):
        r = await c.post(f"{base}/incidents", json={"title": title, "severity": "SEV-3"})
        assert r.status_code == 201, r.text
    await c.post(f"{base}/services", json={"name": "pay_api", "kind": "application", "tier": 2})
    await c.post(f"{base}/services", json={"name": "payxapi", "kind": "application", "tier": 2})

    async def total(path: str, q: str) -> int:
        r = await c.get(f"{base}/{path}", params={"q": q})
        assert r.status_code == 200, r.text
        body = r.json()
        if isinstance(body, list):
            return len(body)
        return body["total"] if "total" in body else len(body["items"])

    # Unescaped, '%%%' matches every row; escaped it matches only text containing '%%%' (none).
    assert await total("incidents", "%%%") == 0
    assert await total("incidents", "%") == 1  # only the title that really contains '%'
    assert await total("incidents", "100%") == 1
    assert await total("alerts", "%%%") == 0
    assert await total("services", "pay_api") == 1  # '_' would otherwise also match 'payxapi'
    assert await total("audit-events", "%%%") == 0
