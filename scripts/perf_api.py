"""Latency of read/write API endpoints at fixed concurrency against a locally running API.


Usage: PERF_OWNER_DSN=postgresql://owner:pw@host/db python scripts/perf_api.py out.json

PERF_API_URL defaults to a local API. PERF_OWNER_DSN is optional: when set, the benchmark org's API quota
is lifted so latency rather than 429s is measured. Only point it at a disposable database.
"""

import asyncio
import json
import os
import secrets
import statistics
import subprocess
import sys
import time
import uuid

import httpx

BASE = os.environ.get("PERF_API_URL", "http://127.0.0.1:8000/api/v1")


async def session() -> tuple[httpx.AsyncClient, str]:
    c = httpx.AsyncClient(base_url=BASE, timeout=30)
    email = f"perf-{uuid.uuid4().hex[:8]}@example.com"
    r = await c.post(
        "/auth/register",
        json={
            "email": email,
            "password": secrets.token_urlsafe(18),
            "full_name": "Perf",
        },
    )
    r.raise_for_status()
    c.headers["X-CSRF-Token"] = c.cookies.get("sentinel_csrf") or ""
    org = (await c.post("/orgs", json={"name": f"Perf {uuid.uuid4().hex[:6]}"})).json()
    c.headers["X-CSRF-Token"] = c.cookies.get("sentinel_csrf") or ""
    return c, org["id"]


async def run(c, method, path, body, n, conc):
    lat, errors, codes = [], 0, {}
    sem = asyncio.Semaphore(conc)

    async def one(i):
        nonlocal errors
        async with sem:
            b = (
                dict(body, title=f"{body['title']} {i}")
                if body and "title" in body
                else body
            )
            t = time.perf_counter()
            r = await c.request(method, path, json=b)
            lat.append((time.perf_counter() - t) * 1000)
            if r.status_code >= 400:
                errors += 1
                codes[r.status_code] = codes.get(r.status_code, 0) + 1

    t0 = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(n)))
    wall = time.perf_counter() - t0
    q = statistics.quantiles(lat, n=100)
    return {
        "n": n,
        "concurrency": conc,
        "p50_ms": round(q[49], 1),
        "p95_ms": round(q[94], 1),
        "p99_ms": round(q[98], 1),
        "max_ms": round(max(lat), 1),
        "rps": round(n / wall, 1),
        "errors": errors,
        "error_codes": codes,
    }


async def main():
    c, org = await session()
    dsn = os.environ.get("PERF_OWNER_DSN")
    if dsn:  # benchmark org only: lift the per-org API quota (default 1200/min)
        org_uuid = uuid.UUID(org)  # validated: only a UUID reaches the SQL text
        sql = f"update org_quotas set api_rate_limit_per_minute = 1000000 where org_id = '{org_uuid}'"  # noqa: S608
        subprocess.run(["psql", dsn, "-qc", sql], check=True)  # noqa: S603,S607,ASYNC221 (setup, before timing)
    else:
        print(
            "PERF_OWNER_DSN not set: the org quota applies and requests beyond it return 429",
            file=sys.stderr,
        )
    svc = (
        await c.post(
            f"/orgs/{org}/services",
            json={"name": "checkout", "kind": "application", "tier": 1},
        )
    ).json()
    for i in range(200):  # realistic list sizes for the read benchmarks
        await c.post(
            f"/orgs/{org}/incidents",
            json={
                "title": f"seed {i}",
                "severity": "SEV-3",
                "service_ids": [svc["id"]],
            },
        )
    cases = [
        ("GET", f"/orgs/{org}/incidents?limit=50", None),
        ("GET", f"/orgs/{org}/incidents?limit=50&q=seed%2019", None),
        ("GET", f"/orgs/{org}/services", None),
        ("GET", f"/orgs/{org}/alerts?limit=50", None),
        ("GET", f"/orgs/{org}/audit-events?limit=50", None),
        ("GET", "/auth/me", None),
        (
            "POST",
            f"/orgs/{org}/incidents",
            {"title": "perf", "severity": "SEV-3", "service_ids": [svc["id"]]},
        ),
    ]
    out = []
    for conc in (1, 10, 25):
        for m, p, b in cases:
            await run(c, m, p, b, 20, conc)  # warm-up
            res = await run(c, m, p, b, 300, conc)
            out.append(
                {
                    "endpoint": f"{m} {p.split('?')[0].replace(org, '{org}')}"
                    + ("?q" if "q=" in p else ""),
                    **res,
                }
            )
            print(json.dumps(out[-1]), flush=True)
    return out


if __name__ == "__main__":
    results = asyncio.run(main())
    with open(sys.argv[1], "w") as fh:
        json.dump(results, fh, indent=1)
