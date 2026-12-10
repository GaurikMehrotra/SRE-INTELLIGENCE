"""Evaluation runs (dedicated ``evaluation`` queue: live runs take many minutes)."""

from __future__ import annotations

import uuid

from app.core.logging import get_logger
from app.modules.evaluation import service
from app.workers.celery_app import celery_app
from app.workers.runtime import run_async

log = get_logger(__name__)


async def _run(org_id: uuid.UUID, run_id: uuid.UUID) -> str:
    try:
        return await service.execute(org_id, run_id)
    except Exception as exc:
        log.exception("evaluation_run_failed", run_id=str(run_id))
        return await service._finish(
            org_id, run_id, "failed", error=f"{type(exc).__name__}: {str(exc)[:500]}"
        )


@celery_app.task(
    name="sentinel.evaluation.run", acks_late=False, soft_time_limit=6 * 3600, time_limit=6 * 3600 + 60
)
def run_evaluation(org_id: str, run_id: str) -> str:
    return run_async(_run(uuid.UUID(org_id), uuid.UUID(run_id)))
