"""Run async domain code from Celery tasks on a persistent per-process event loop."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Coroutine
from typing import Any, TypeVar

from celery.signals import worker_init, worker_process_init

from app.core.logging import configure_logging, get_logger

T = TypeVar("T")
_loop: asyncio.AbstractEventLoop | None = None
log = get_logger(__name__)


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
    return _loop


@worker_init.connect
def _init_main(**_: Any) -> None:
    """Main worker process: reset the multiprocess metrics dir and serve aggregated metrics on :9100."""
    configure_logging()
    mp_dir = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if not mp_dir:
        return
    shutil.rmtree(mp_dir, ignore_errors=True)
    os.makedirs(mp_dir, exist_ok=True)
    from prometheus_client import CollectorRegistry, multiprocess, start_http_server

    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
    try:
        # 0.0.0.0 lets Prometheus scrape a containerised worker; set 127.0.0.1 when running on a host.
        addr = os.environ.get("SENTINEL_WORKER_METRICS_ADDR", "0.0.0.0")  # noqa: S104  # nosec B104
        start_http_server(9100, addr=addr, registry=registry)
    except OSError as exc:  # pragma: no cover - port in use (e.g. several workers on one host)
        log.warning("worker_metrics_server_failed", error=str(exc))


@worker_process_init.connect
def _init_child(**_: Any) -> None:
    configure_logging()
    global _loop
    _loop = None  # never reuse a loop (or DB pool) inherited from the parent process


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    return _get_loop().run_until_complete(coro)
