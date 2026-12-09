"""Instrumented dependency clients: other services (HTTP), PostgreSQL and the Redis queue."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import httpx
import redis.asyncio as aioredis
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from sentinel_demo.config import CONFIG
from sentinel_demo.faults import FAULTS
from sentinel_demo.telemetry import DB_POOL, DEP_DURATION, DEP_REQUESTS, log, request_id_var, tracer


class DependencyError(Exception):
    def __init__(self, target: str, message: str, status: int | None = None):
        super().__init__(message)
        self.target, self.status = target, status


_http: httpx.AsyncClient | None = None
_pool: asyncpg.Pool | None = None
_redis: aioredis.Redis | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(CONFIG.http_timeout, connect=1.0))
    return _http


async def call(target: str, method: str, path: str, *, json_body: Any = None) -> Any:
    """Call another service with a CLIENT span, trace propagation, metrics and error logging."""
    url = f"{CONFIG.url_for(target)}{path}"
    start = time.perf_counter()
    with tracer.start_as_current_span(f"{method} {target}{path.split('?')[0]}", kind=SpanKind.CLIENT) as span:
        span.set_attribute("peer.service", target)
        span.set_attribute("http.method", method)
        span.set_attribute("http.url", url)
        span.set_attribute("sentinel.dependency.kind", "external" if target == "partner-api" else "http")
        headers: dict[str, str] = {"x-request-id": request_id_var.get()}
        propagate.inject(headers)
        outcome = "success"
        try:
            await FAULTS.before_outbound()
            resp = await http().request(method, url, json=json_body, headers=headers)
            span.set_attribute("http.status_code", resp.status_code)
            if resp.status_code >= 500:
                outcome = "error"
                span.set_status(Status(StatusCode.ERROR, f"{target} returned {resp.status_code}"))
                log.error(f"dependency call failed: {target} returned {resp.status_code}",
                          extra={"dependency": target, "http_status_code": resp.status_code, "event": "dependency_error",
                                 "error_type": "UpstreamHTTPError"})
                raise DependencyError(target, f"{target} returned {resp.status_code}", resp.status_code)
            if resp.status_code >= 400:
                return {"status": resp.status_code, "body": resp.json() if resp.content else None}
            return resp.json() if resp.content else None
        except (httpx.TimeoutException, TimeoutError) as exc:
            outcome = "timeout"
            span.set_status(Status(StatusCode.ERROR, "timeout"))
            span.record_exception(exc)
            log.error(f"dependency call timed out: {target}", extra={"dependency": target, "event": "dependency_timeout",
                                                                      "error_type": type(exc).__name__})
            raise DependencyError(target, f"timeout calling {target}") from exc
        except httpx.TransportError as exc:
            outcome = "error"
            span.set_status(Status(StatusCode.ERROR, "connection error"))
            span.record_exception(exc)
            log.error(f"dependency connection error: {target}: {type(exc).__name__}",
                      extra={"dependency": target, "event": "dependency_error", "error_type": type(exc).__name__})
            raise DependencyError(target, f"cannot reach {target}") from exc
        finally:
            DEP_REQUESTS.labels(target, outcome).inc()
            DEP_DURATION.labels(target).observe(time.perf_counter() - start)


# --- PostgreSQL ------------------------------------------------------------------------------------------
async def init_db() -> asyncpg.Pool:
    global _pool
    for attempt in range(30):
        try:
            _pool = await asyncpg.create_pool(CONFIG.db_dsn, min_size=2, max_size=CONFIG.db_pool_max,
                                              command_timeout=10, timeout=5)
            break
        except (OSError, asyncpg.PostgresError) as exc:
            log.warning(f"database not ready ({exc}); retrying", extra={"event": "startup"})
            await asyncio.sleep(min(5, 1 + attempt))
    if _pool is None:
        raise RuntimeError("database unavailable")
    async with _pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(4242)")
        await conn.execute(SCHEMA)
        if not await conn.fetchval("SELECT count(*) FROM items"):
            await conn.executemany(
                "INSERT INTO items (sku, name, price_cents, stock) VALUES ($1, $2, $3, $4)",
                [(f"SKU-{i:04d}", f"Product {i}", 500 + i * 37, 100_000) for i in range(1, 51)],
            )
            await conn.executemany(
                "INSERT INTO customers (id, name, tier) VALUES ($1, $2, $3)",
                [(i, f"Customer {i}", "gold" if i % 10 == 0 else "standard") for i in range(1, 201)],
            )
    update_pool_gauges()
    return _pool


SCHEMA = """
CREATE TABLE IF NOT EXISTS items (sku text PRIMARY KEY, name text NOT NULL, price_cents int NOT NULL, stock int NOT NULL);
CREATE TABLE IF NOT EXISTS customers (id int PRIMARY KEY, name text NOT NULL, tier text NOT NULL);
CREATE TABLE IF NOT EXISTS orders (id bigserial PRIMARY KEY, customer_id int NOT NULL, sku text NOT NULL,
  quantity int NOT NULL, amount_cents int NOT NULL, status text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS payments (id bigserial PRIMARY KEY, order_ref text NOT NULL, amount_cents int NOT NULL,
  provider_ref text, status text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
"""


def update_pool_gauges() -> None:
    if _pool is None:
        return
    size, idle = _pool.get_size(), _pool.get_idle_size()
    DB_POOL.labels("in_use").set(size - idle)
    DB_POOL.labels("idle").set(idle)
    DB_POOL.labels("max").set(_pool.get_max_size())


@asynccontextmanager
async def db_conn(operation: str, statement: str) -> AsyncIterator[asyncpg.Connection]:
    """Acquire a connection inside a CLIENT span for ``demo-db`` (pool waits count towards the span)."""
    assert _pool is not None
    start = time.perf_counter()
    outcome = "success"
    with tracer.start_as_current_span(f"{operation} shop", kind=SpanKind.CLIENT) as span:
        span.set_attribute("peer.service", "demo-db")
        span.set_attribute("db.system", "postgresql")
        span.set_attribute("db.operation", operation)
        span.set_attribute("db.statement", statement)
        span.set_attribute("sentinel.dependency.kind", "database")
        try:
            await FAULTS.before_db()
            async with _pool.acquire(timeout=2.0) as conn:
                update_pool_gauges()
                yield conn
        except (TimeoutError, asyncpg.PostgresError, OSError) as exc:
            outcome = "timeout" if isinstance(exc, TimeoutError) else "error"
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            span.record_exception(exc)
            msg = ("database connection pool exhausted: timed out acquiring a connection"
                   if isinstance(exc, TimeoutError) else f"database error: {type(exc).__name__}")
            log.error(msg, extra={"dependency": "demo-db", "event": "db_error", "error_type": type(exc).__name__})
            raise DependencyError("demo-db", msg) from exc
        finally:
            update_pool_gauges()
            DEP_REQUESTS.labels("demo-db", outcome).inc()
            DEP_DURATION.labels("demo-db").observe(time.perf_counter() - start)


async def hold_connections(count: int) -> None:
    """connection_exhaustion fault: check out pool connections and keep them."""
    assert _pool is not None
    for _ in range(count):
        try:
            conn = await _pool.acquire(timeout=1.0)
        except TimeoutError:
            break
        FAULTS._held.append(lambda c=conn: asyncio.ensure_future(_pool.release(c)))  # type: ignore[union-attr]
    update_pool_gauges()


# --- Redis queue -----------------------------------------------------------------------------------------
QUEUE_NAME = "notifications"


def queue() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(CONFIG.redis_url, decode_responses=True, socket_timeout=3)
    return _redis


async def publish(message: dict[str, Any]) -> None:
    with tracer.start_as_current_span(f"publish {QUEUE_NAME}", kind=SpanKind.PRODUCER) as span:
        span.set_attribute("messaging.system", "redis")
        span.set_attribute("messaging.destination.name", QUEUE_NAME)
        span.set_attribute("peer.service", "demo-redis")
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        start = time.perf_counter()
        try:
            await queue().lpush(QUEUE_NAME, json.dumps({**message, "_trace": carrier,
                                                        "_request_id": request_id_var.get()}))
            DEP_REQUESTS.labels("demo-redis", "success").inc()
        except Exception as exc:
            DEP_REQUESTS.labels("demo-redis", "error").inc()
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise DependencyError("demo-redis", "queue publish failed") from exc
        finally:
            DEP_DURATION.labels("demo-redis").observe(time.perf_counter() - start)


def consumer_span(carrier: dict[str, str]) -> Any:
    ctx = propagate.extract(carrier)
    return tracer.start_as_current_span(f"process {QUEUE_NAME}", context=ctx, kind=SpanKind.CONSUMER)


current_span = trace.get_current_span
