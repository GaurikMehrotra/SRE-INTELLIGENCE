"""AI analysis and approved-action execution tasks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.db import session_scope
from app.core.logging import get_logger
from app.modules.actions import service as actions
from app.modules.actions.models import ActionRequest
from app.modules.ai import service as ai
from app.modules.ai.models import AIAnalysis
from app.modules.orgs.models import Organization
from app.workers.celery_app import celery_app
from app.workers.runtime import run_async

log = get_logger(__name__)


async def _analysis(org_id: uuid.UUID, analysis_id: uuid.UUID) -> str:
    try:
        async with session_scope(org_id=org_id) as db:
            org = await db.get(Organization, org_id)
            if org is None:
                return "skipped"
            return (await ai.execute(db, org, analysis_id)).status
    except Exception as exc:
        log.exception("ai_task_failed", analysis_id=str(analysis_id))
        async with session_scope(org_id=org_id) as db:
            a = await db.get(AIAnalysis, analysis_id)
            if a is not None and a.status == "pending":
                a.status, a.error, a.completed_at = "failed", type(exc).__name__, datetime.now(UTC)
        return "failed"


@celery_app.task(name="sentinel.ai.run_analysis", soft_time_limit=240, time_limit=270)
def run_analysis(org_id: str, analysis_id: str) -> str:
    return run_async(_analysis(uuid.UUID(org_id), uuid.UUID(analysis_id)))


async def _execute(org_id: uuid.UUID, action_id: uuid.UUID) -> str:
    try:
        async with session_scope(org_id=org_id) as db:
            org = await db.get(Organization, org_id)
            if org is None:
                return "skipped"
            return (await actions.execute(db, org, action_id)).status
    except Exception as exc:
        log.exception("action_task_failed", action_id=str(action_id))
        async with session_scope(org_id=org_id) as db:
            a = await db.get(ActionRequest, action_id)
            if a is not None and a.status in ("approved", "executing"):
                a.status, a.error, a.completed_at = "failed", type(exc).__name__, datetime.now(UTC)
        return "failed"


@celery_app.task(name="sentinel.actions.execute", acks_late=False, soft_time_limit=90, time_limit=120)
def execute_action(org_id: str, action_id: str) -> str:
    # acks_late=False: a remediation must never be re-delivered and executed twice after a worker crash
    return run_async(_execute(uuid.UUID(org_id), uuid.UUID(action_id)))
