"""One FastAPI application that becomes any of the demo services, selected by ``SERVICE_NAME``.

Topology (caller → callee):
  api-gateway → user-service, order-service, inventory-service
  order-service → user-service, inventory-service, payment-service, demo-db, demo-redis (queue)
  payment-service → partner-api, demo-db
  inventory-service → demo-db ; user-service → demo-db
  notification-service (queue consumer) → partner-api
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from sentinel_demo import deps
from sentinel_demo.config import CONFIG, USES_DB, USES_QUEUE
from sentinel_demo.deps import DependencyError, call, db_conn
from sentinel_demo.faults import FAULT_TYPES, FAULTS
from sentinel_demo.telemetry import (
    QUEUE_DEPTH,
    route_template,
    set_version,
    setup_telemetry,
    telemetry_middleware,
)

log = setup_telemetry()
SERVICE = CONFIG.service
_bg: list[asyncio.Task[Any]] = []


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if SERVICE in USES_DB:
        await deps.init_db()
    if SERVICE == "notification-service":
        _bg.append(asyncio.create_task(_consume_notifications()))
    if SERVICE in USES_QUEUE:
        _bg.append(asyncio.create_task(_sample_queue_depth()))
    _bg.append(asyncio.create_task(_noisy_logs()))
    log.info(f"{SERVICE} {CONFIG.version} started", extra={"event": "startup"})
    yield
    for t in _bg:
        t.cancel()


app = FastAPI(title=SERVICE, lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def fault_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    path = request.url.path
    if path in ("/health", "/metrics") or path.startswith("/chaos"):
        return await call_next(request)
    route = path
    for r in app.router.routes:
        match, _ = r.matches(request.scope)  # type: ignore[attr-defined]
        if match.name == "FULL":
            route = getattr(r, "path", path)
            break
    request.scope["route_template"] = route
    blocked = await FAULTS.before_request(route)
    if blocked:
        status, message = blocked
        log.error(message, extra={"http_route": route, "http_status_code": status, "event": "fault",
                                  "error_type": "ServiceUnavailable" if status == 503 else "InternalError"})
        return JSONResponse({"error": message}, status_code=status)
    return await call_next(request)


# Registered after the fault middleware so it is the outer layer: short-circuited requests are measured too.
app.middleware("http")(telemetry_middleware)


@app.exception_handler(DependencyError)
async def dependency_error(_: Request, exc: DependencyError) -> JSONResponse:
    status = 503 if exc.status in (None, 503) else 502
    return JSONResponse({"error": str(exc), "dependency": exc.target}, status_code=status)


# --- platform endpoints ----------------------------------------------------------------------------------
@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": SERVICE, "version": CONFIG.version,
            "faults": [f["type"] for f in FAULTS.list()]}


@app.get("/metrics")
async def metrics() -> Response:
    if FAULTS.active("telemetry_drop"):
        return Response("telemetry export disabled by fault", status_code=503)
    deps.update_pool_gauges()
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _auth(authorization: str | None) -> None:
    if not CONFIG.chaos_token or authorization != f"Bearer {CONFIG.chaos_token}":
        raise HTTPException(status_code=401, detail="invalid chaos token")


class FaultIn(BaseModel):
    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    duration_seconds: int = 900


class DeployIn(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    defect: dict[str, Any] | None = None  # e.g. {"rate": 0.4, "route": "/charge", "message": "..."}


@app.get("/chaos")
async def chaos_state(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    return {"service": SERVICE, "version": CONFIG.version, "faults": FAULTS.list(), "fault_types": FAULT_TYPES}


@app.post("/chaos/faults")
async def inject(body: FaultIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    if body.type not in FAULT_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown fault type {body.type}")
    if body.type in ("db_slowdown", "connection_exhaustion") and SERVICE not in USES_DB:
        raise HTTPException(status_code=422, detail=f"{SERVICE} has no database")
    fault = FAULTS.set(body.type, body.params, body.duration_seconds)
    if body.type == "cpu_burn":
        FAULTS.start_cpu(int(body.params.get("threads", 2)))
    elif body.type == "memory_pressure":
        target = int(CONFIG.memory_limit_bytes * min(0.95, float(body.params.get("target_ratio", 0.9))))
        await asyncio.to_thread(FAULTS.grow_memory, target, _rss_bytes())
    elif body.type == "connection_exhaustion":
        await deps.hold_connections(int(body.params.get("hold", CONFIG.db_pool_max)))
    log.warning(f"fault injected: {body.type}", extra={"event": "chaos", "fault": body.type})
    return {"service": SERVICE, "fault": fault.as_dict()}


@app.delete("/chaos/faults")
async def clear(fault_type: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    FAULTS.clear(fault_type)
    log.info(f"fault cleared: {fault_type or 'all'}", extra={"event": "chaos"})
    return {"service": SERVICE, "faults": FAULTS.list()}


@app.post("/chaos/deploy")
async def deploy(body: DeployIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Simulated deployment: switch the running version; a defective release enables ``bad_release``."""
    _auth(authorization)
    previous = CONFIG.version
    set_version(body.version)
    FAULTS.clear("bad_release")
    if body.defect:
        FAULTS.set("bad_release", body.defect, int(body.defect.get("duration_seconds", 1800)))
    log.info(f"deployed {SERVICE} {previous} -> {body.version}",
             extra={"event": "deployment", "previous_version": previous, "new_version": body.version})
    return {"service": SERVICE, "previous_version": previous, "version": body.version}


def _rss_bytes() -> int:
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        return 0


# --- background tasks ------------------------------------------------------------------------------------
async def _sample_queue_depth() -> None:
    while True:
        with contextlib.suppress(Exception):
            QUEUE_DEPTH.labels(deps.QUEUE_NAME).set(await deps.queue().llen(deps.QUEUE_NAME))
        await asyncio.sleep(5)


async def _noisy_logs() -> None:
    noise = ["cache miss ratio above 0.4", "retrying idempotent GET (attempt 1)", "slow GC pause 45ms",
             "feature flag refresh took 120ms", "connection reused after keepalive timeout"]
    while True:
        f = FAULTS.active("noisy_logs")
        if f:
            for _ in range(int(f.params.get("per_second", 20))):
                log.warning(random.choice(noise), extra={"event": "noise"})
            await asyncio.sleep(1)
        else:
            await asyncio.sleep(2)


async def _consume_notifications() -> None:
    r = deps.queue()
    while True:
        try:
            item = await r.brpop(deps.QUEUE_NAME, timeout=2)
            if not item:
                continue
            msg = json.loads(item[1])
            with deps.consumer_span(msg.get("_trace", {})) as span:
                span.set_attribute("messaging.system", "redis")
                span.set_attribute("order_id", str(msg.get("order_id")))
                blocked = await FAULTS.before_request("/consumer")
                if blocked:
                    log.error(blocked[1], extra={"event": "fault"})
                    continue
                try:
                    await call("partner-api", "POST", "/v1/notify", json_body={"order_id": msg.get("order_id")})
                    log.info("notification delivered", extra={"event": "notification_sent", "order_id": msg.get("order_id")})
                except DependencyError:
                    # Re-queue at the back with a small delay so failures build a visible backlog.
                    await r.lpush(deps.QUEUE_NAME, item[1])
                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep consuming
            log.error(f"consumer error: {type(exc).__name__}", extra={"event": "consumer_error"})
            await asyncio.sleep(1)


# --- business routes per service -------------------------------------------------------------------------
class OrderIn(BaseModel):
    customer_id: int = Field(ge=1, le=200)
    sku: str
    quantity: int = Field(ge=1, le=10)


if SERVICE == "api-gateway":

    @app.get("/api/products")
    async def products() -> Any:
        return await call("inventory-service", "GET", "/items")

    @app.get("/api/users/{user_id}")
    async def get_user(user_id: int) -> Any:
        return await call("user-service", "GET", f"/users/{user_id}")

    @app.post("/api/orders")
    async def place_order(body: OrderIn) -> Any:
        result = await call("order-service", "POST", "/orders", json_body=body.model_dump())
        if isinstance(result, dict) and result.get("status") in (400, 404, 409, 422):
            return JSONResponse(result.get("body"), status_code=result["status"])
        return result

elif SERVICE == "user-service":

    @app.get("/users/{user_id}")
    async def user(user_id: int) -> Any:
        async with db_conn("SELECT", "SELECT id, name, tier FROM customers WHERE id = $1") as conn:
            row = await conn.fetchrow("SELECT id, name, tier FROM customers WHERE id = $1", user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="customer not found")
        return dict(row)

elif SERVICE == "inventory-service":

    @app.get("/items")
    async def items() -> Any:
        async with db_conn("SELECT", "SELECT sku, name, price_cents, stock FROM items LIMIT $1") as conn:
            rows = await conn.fetch("SELECT sku, name, price_cents, stock FROM items ORDER BY sku LIMIT 20")
        return [dict(r) for r in rows]

    class ReserveIn(BaseModel):
        sku: str
        quantity: int

    @app.post("/reserve")
    async def reserve(body: ReserveIn) -> Any:
        async with db_conn("UPDATE", "UPDATE items SET stock = stock - $1 WHERE sku = $2 RETURNING price_cents") as conn:
            price = await conn.fetchval(
                "UPDATE items SET stock = stock - $1 WHERE sku = $2 AND stock >= $1 RETURNING price_cents",
                body.quantity, body.sku,
            )
        if price is None:
            raise HTTPException(status_code=409, detail="insufficient stock or unknown sku")
        return {"sku": body.sku, "reserved": body.quantity, "price_cents": price}

elif SERVICE == "payment-service":

    class ChargeIn(BaseModel):
        order_ref: str
        amount_cents: int

    @app.post("/charge")
    async def charge(body: ChargeIn) -> Any:
        auth = await call("partner-api", "POST", "/v1/payments/authorize",
                          json_body={"amount_cents": body.amount_cents, "reference": body.order_ref})
        async with db_conn("INSERT", "INSERT INTO payments (order_ref, amount_cents, provider_ref, status) VALUES (...)") as conn:
            await conn.execute(
                "INSERT INTO payments (order_ref, amount_cents, provider_ref, status) VALUES ($1, $2, $3, 'captured')",
                body.order_ref, body.amount_cents, (auth or {}).get("authorization_id"),
            )
        return {"status": "captured", "authorization_id": (auth or {}).get("authorization_id")}

elif SERVICE == "order-service":

    @app.post("/orders")
    async def create_order(body: OrderIn) -> Any:
        customer = await call("user-service", "GET", f"/users/{body.customer_id}")
        if isinstance(customer, dict) and customer.get("status") == 404:
            raise HTTPException(status_code=404, detail="customer not found")
        reservation = await call("inventory-service", "POST", "/reserve",
                                 json_body={"sku": body.sku, "quantity": body.quantity})
        if isinstance(reservation, dict) and reservation.get("status") == 409:
            raise HTTPException(status_code=409, detail="insufficient stock")
        amount = int(reservation["price_cents"]) * body.quantity
        async with db_conn("INSERT", "INSERT INTO orders (...) VALUES (...) RETURNING id") as conn:
            order_id = await conn.fetchval(
                "INSERT INTO orders (customer_id, sku, quantity, amount_cents, status) "
                "VALUES ($1, $2, $3, $4, 'pending') RETURNING id",
                body.customer_id, body.sku, body.quantity, amount,
            )
        await call("payment-service", "POST", "/charge", json_body={"order_ref": f"ord-{order_id}", "amount_cents": amount})
        async with db_conn("UPDATE", "UPDATE orders SET status = 'paid' WHERE id = $1") as conn:
            await conn.execute("UPDATE orders SET status = 'paid' WHERE id = $1", order_id)
        await deps.publish({"order_id": order_id, "customer_id": body.customer_id})
        log.info("order placed", extra={"event": "order_placed", "order_id": order_id, "amount_cents": amount})
        return {"order_id": order_id, "status": "paid", "amount_cents": amount}

    @app.get("/orders/{order_id}")
    async def get_order(order_id: int) -> Any:
        async with db_conn("SELECT", "SELECT * FROM orders WHERE id = $1") as conn:
            row = await conn.fetchrow("SELECT id, customer_id, sku, quantity, amount_cents, status FROM orders WHERE id = $1",
                                      order_id)
        if row is None:
            raise HTTPException(status_code=404, detail="order not found")
        return dict(row)

elif SERVICE == "partner-api":

    class AuthorizeIn(BaseModel):
        amount_cents: int
        reference: str

    @app.post("/v1/payments/authorize")
    async def authorize(body: AuthorizeIn) -> Any:
        await asyncio.sleep(random.uniform(0.02, 0.08))  # typical third-party latency
        return {"authorization_id": f"auth_{random.getrandbits(48):012x}", "approved": True}

    @app.post("/v1/notify")
    async def notify(body: dict[str, Any]) -> Any:
        await asyncio.sleep(random.uniform(0.01, 0.03))
        return {"delivered": True}

elif SERVICE == "notification-service":

    @app.get("/stats")
    async def stats() -> Any:
        return {"queue_depth": await deps.queue().llen(deps.QUEUE_NAME)}


_ = route_template  # used by telemetry middleware
FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics,chaos")
