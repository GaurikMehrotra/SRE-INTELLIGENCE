"""Telemetry for demo services: OTel traces + logs (OTLP), Prometheus metrics, JSON stdout logs."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from fastapi import Request, Response
from opentelemetry import trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

from sentinel_demo.config import CONFIG
from sentinel_demo.faults import FAULTS

request_id_var: ContextVar[str] = ContextVar("request_id", default="")

# --- Prometheus metrics (service/tenant labels are attached by the scrape config) -----------------------
HTTP_REQUESTS = Counter("sentinel_http_requests", "HTTP requests", ["route", "method", "status_code", "status_class"])
HTTP_DURATION = Histogram(
    "sentinel_http_request_duration_seconds", "HTTP request duration", ["route", "method"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 8, 13),
)
DEP_REQUESTS = Counter("sentinel_dependency_requests", "Outbound dependency calls", ["target", "outcome"])
DEP_DURATION = Histogram(
    "sentinel_dependency_duration_seconds", "Outbound dependency call duration", ["target"],
    buckets=(0.002, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5),
)
DB_POOL = Gauge("sentinel_db_pool_connections", "Database pool connections", ["state"])
QUEUE_DEPTH = Gauge("sentinel_queue_depth", "Messages waiting in a queue", ["queue"])
MEMORY_LIMIT = Gauge("sentinel_memory_limit_bytes", "Configured container memory limit")
SERVICE_INFO = Gauge("sentinel_service_info", "Running service version", ["version"])


class DroppableSpanProcessor(SpanProcessor):
    """Wraps the exporter processor so the telemetry_drop fault can stop span export."""

    def __init__(self, inner: SpanProcessor):
        self.inner = inner

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        self.inner.on_start(span, parent_context=parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        if FAULTS.active("telemetry_drop"):
            return
        self.inner.on_end(span)

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


class FaultFilter(logging.Filter):
    """Applies clock skew and telemetry drop faults to emitted log records."""

    def __init__(self, export: bool):
        super().__init__()
        self.export = export

    def filter(self, record: logging.LogRecord) -> bool:
        if self.export and FAULTS.active("telemetry_drop"):
            return False
        skew = FAULTS.active("clock_skew")
        if skew and not getattr(record, "_skewed", False):
            record.created += float(skew.params.get("offset_seconds", 300))
            record._skewed = True  # type: ignore[attr-defined]
        record.request_id = request_id_var.get()  # type: ignore[attr-defined]
        return True


class JsonFormatter(logging.Formatter):
    RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "_skewed", "request_id"}

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span().get_span_context()
        doc: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname, "service": CONFIG.service, "version": CONFIG.version,
            "message": record.getMessage(), "request_id": getattr(record, "request_id", ""),
        }
        if span.is_valid:
            doc["trace_id"], doc["span_id"] = f"{span.trace_id:032x}", f"{span.span_id:016x}"
        for k, v in record.__dict__.items():
            if k not in self.RESERVED:
                doc[k] = v
        return json.dumps(doc, default=str)


def setup_telemetry() -> logging.Logger:
    resource = Resource.create({
        "service.name": CONFIG.service, "service.version": CONFIG.version,
        "deployment.environment": CONFIG.environment, "sentinel.tenant": CONFIG.tenant,
    })
    tracer_provider = TracerProvider(resource=resource)
    logger = logging.getLogger("demo")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(JsonFormatter())
    stdout.addFilter(FaultFilter(export=False))
    logger.addHandler(stdout)
    if CONFIG.otlp_endpoint:
        base = CONFIG.otlp_endpoint.rstrip("/")
        tracer_provider.add_span_processor(
            DroppableSpanProcessor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces")))
        )
        log_provider = LoggerProvider(resource=resource)
        log_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{base}/v1/logs")))
        set_logger_provider(log_provider)
        otel_handler = LoggingHandler(level=logging.INFO, logger_provider=log_provider)
        otel_handler.addFilter(FaultFilter(export=True))
        logger.addHandler(otel_handler)
    trace.set_tracer_provider(tracer_provider)
    logger.propagate = False
    MEMORY_LIMIT.set(CONFIG.memory_limit_bytes)
    SERVICE_INFO.labels(CONFIG.version).set(1)
    return logger


def set_version(new_version: str) -> None:
    SERVICE_INFO.clear()
    CONFIG.version = new_version
    SERVICE_INFO.labels(new_version).set(1)


tracer = trace.get_tracer("sentinel-demo")
log = logging.getLogger("demo")


def route_template(request: Request) -> str:
    route = request.scope.get("route")
    if route is not None:
        return getattr(route, "path", request.url.path)
    return request.scope.get("route_template", "unmatched")


async def telemetry_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.url.path in ("/metrics", "/health") or request.url.path.startswith("/chaos"):
        return await call_next(request)
    rid = request.headers.get("x-request-id") or f"req_{uuid.uuid4().hex[:16]}"
    token = request_id_var.set(rid)
    start = time.perf_counter()
    status = 500
    try:
        span = trace.get_current_span()
        span.set_attribute("request_id", rid)
        response = await call_next(request)
        status = response.status_code
        response.headers["x-request-id"] = rid
        return response
    finally:
        route = route_template(request)
        elapsed = time.perf_counter() - start
        HTTP_REQUESTS.labels(route, request.method, str(status), f"{status // 100}xx").inc()
        HTTP_DURATION.labels(route, request.method).observe(elapsed)
        if status >= 500:
            log.error("request failed", extra={"http_route": route, "http_status_code": status,
                                               "duration_ms": round(elapsed * 1000, 1), "event": "http_request"})
        elif elapsed > 1.0:
            log.warning("slow request", extra={"http_route": route, "http_status_code": status,
                                               "duration_ms": round(elapsed * 1000, 1), "event": "http_request"})
        request_id_var.reset(token)
