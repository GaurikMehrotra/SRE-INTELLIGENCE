"""Periodic service-registry jobs: health snapshots and trace-based dependency discovery."""

from __future__ import annotations

from typing import Any

from app.modules.services import service as services
from app.workers.celery_app import celery_app
from app.workers.common import for_each_org
from app.workers.runtime import run_async


@celery_app.task(name="sentinel.detection.refresh_health", ignore_result=True, expires=120)
def refresh_health() -> dict[str, Any]:
    return run_async(for_each_org(services.refresh_org_health, "refresh_health"))


async def _discover(db: Any, org: Any) -> dict[str, Any]:
    return (await services.discover_dependencies(db, org)).model_dump()


@celery_app.task(name="sentinel.correlation.discover_dependencies", ignore_result=True, expires=300)
def discover_dependencies() -> dict[str, Any]:
    return run_async(for_each_org(_discover, "discover_dependencies"))
