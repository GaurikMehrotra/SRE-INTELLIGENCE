"""Detection, escalation and correlation tasks."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from app.core.db import session_scope
from app.core.logging import get_logger
from app.modules.alerts import engine
from app.modules.correlation import engine as correlation
from app.modules.correlation.models import CorrelationRun
from app.modules.incidents import service as incidents
from app.modules.orgs.models import Organization
from app.workers.celery_app import celery_app
from app.workers.common import for_each_org
from app.workers.runtime import run_async

log = get_logger(__name__)


async def _evaluate(db: Any, org: Organization) -> dict[str, Any]:
    return asdict(await engine.evaluate_org(db, org))


@celery_app.task(name="sentinel.detection.evaluate_rules", ignore_result=True, expires=60)
def evaluate_rules() -> dict[str, Any]:
    return run_async(for_each_org(_evaluate, "evaluate_rules"))


@celery_app.task(name="sentinel.detection.check_escalations", ignore_result=True, expires=60)
def check_escalations() -> dict[str, Any]:
    return run_async(for_each_org(incidents.check_escalations, "check_escalations"))


async def _run_correlation(org_id: uuid.UUID, run_id: uuid.UUID) -> str:
    try:
        async with session_scope(org_id=org_id) as db:
            org = await db.get(Organization, org_id)
            run = await db.get(CorrelationRun, run_id)
            if org is None or run is None or run.status not in ("queued", "running"):
                return "skipped"
            await correlation.correlate(db, org, run)
            return run.status
    except Exception as exc:
        log.exception("correlation_failed", run_id=str(run_id))
        async with session_scope(org_id=org_id) as db:
            run = await db.get(CorrelationRun, run_id)
            if run is not None:
                run.status, run.error, run.finished_at = (
                    "failed",
                    f"{type(exc).__name__}: {exc}"[:2000],
                    datetime.now(UTC),
                )
        return "failed"


@celery_app.task(name="sentinel.correlation.run", acks_late=True, soft_time_limit=170, time_limit=200)
def run_correlation(org_id: str, run_id: str) -> str:
    return run_async(_run_correlation(uuid.UUID(org_id), uuid.UUID(run_id)))
