"""Steady synthetic workload against the api-gateway (the only source of demo traffic)."""

from __future__ import annotations

import asyncio
import os
import random
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI

TARGET = os.environ.get("LOADGEN_TARGET", "http://localhost:8080")
RPS = float(os.environ.get("LOADGEN_RPS", "8"))
stats: Counter[str] = Counter()
started = time.time()


async def _one(client: httpx.AsyncClient) -> None:
    roll = random.random()
    try:
        if roll < 0.55:
            r = await client.get(f"{TARGET}/api/products")
        elif roll < 0.9:
            r = await client.post(f"{TARGET}/api/orders", json={
                "customer_id": random.randint(1, 200), "sku": f"SKU-{random.randint(1, 50):04d}",
                "quantity": random.randint(1, 3)})
        else:
            r = await client.get(f"{TARGET}/api/users/{random.randint(1, 220)}")
        stats[f"{r.status_code // 100}xx"] += 1
    except httpx.HTTPError:
        stats["transport_error"] += 1


async def _run() -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        inflight: set[asyncio.Task[None]] = set()
        while True:
            if len(inflight) < 200:
                t = asyncio.create_task(_one(client))
                inflight.add(t)
                t.add_done_callback(inflight.discard)
            await asyncio.sleep(random.expovariate(RPS))


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(_run())
    yield
    task.cancel()


app = FastAPI(title="loadgen", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "target": TARGET, "rps": RPS, "uptime_s": int(time.time() - started), "responses": stats}
