"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

import app.models
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, get_logger
from app.core.observability import RequestContextMiddleware, metrics_response, setup_tracing
from app.core.redis import close_redis, get_redis
from app.routers import api_router, webhook_router

log = get_logger("sentinel")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    log.info("startup", env=get_settings().env, version=get_settings().version)
    yield
    await close_redis()
    await dispose_engine()


def create_app() -> FastAPI:
    configure_logging()
    s = get_settings()
    app = FastAPI(
        title="SENTINEL API",
        version=s.version,
        description="AI-powered SRE & incident response platform. All tenant routes are scoped by organisation.",
        lifespan=lifespan,
        docs_url="/api/docs" if s.expose_api_docs else None,
        redoc_url="/api/redoc" if s.expose_api_docs else None,
        openapi_url="/api/openapi.json" if s.expose_api_docs else None,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Authorization", "X-Request-ID"],
    )
    install_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(webhook_router, prefix="/api/v1")

    @app.get("/health/live", tags=["platform"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["platform"])
    async def ready() -> dict[str, object]:
        checks: dict[str, str] = {}
        try:
            async with get_sessionmaker()() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # pragma: no cover - availability path
            checks["database"] = f"error: {type(exc).__name__}"
        try:
            await get_redis().ping()
            checks["redis"] = "ok"
        except Exception as exc:  # pragma: no cover
            checks["redis"] = f"error: {type(exc).__name__}"
        ok = all(v == "ok" for v in checks.values())
        if not ok:
            from fastapi.responses import JSONResponse

            return JSONResponse({"status": "unavailable", "checks": checks}, status_code=503)  # type: ignore[return-value]
        return {"status": "ok", "checks": checks, "version": s.version}

    @app.get("/metrics", include_in_schema=False)
    async def metrics():  # type: ignore[no-untyped-def]
        return metrics_response()

    setup_tracing(app)
    return app


app = create_app()  # type: ignore[assignment]  # ASGI entry point "app.main:app"
