"""Maintenance queue: email delivery, retention purge, exports, deletion purge, integration checks."""

from __future__ import annotations

import smtplib
import uuid

from app.core.email import send_email_sync
from app.modules.admin import maintenance
from app.workers.celery_app import celery_app
from app.workers.common import for_each_org
from app.workers.runtime import run_async


@celery_app.task(
    name="sentinel.maintenance.send_email",
    autoretry_for=(smtplib.SMTPException, OSError),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=5,
)
def send_email(to: str, subject: str, text: str) -> None:
    send_email_sync(to, subject, text)


@celery_app.task(name="sentinel.maintenance.build_export", soft_time_limit=900, time_limit=960)
def build_export(org_id: str, export_id: str) -> str:
    return run_async(maintenance.build_export(uuid.UUID(org_id), uuid.UUID(export_id)))


@celery_app.task(name="sentinel.maintenance.purge_retention", ignore_result=True, soft_time_limit=1800)
def purge_retention() -> dict:
    return run_async(for_each_org(maintenance.purge_org, "purge_retention"))


@celery_app.task(name="sentinel.maintenance.purge_deleted_orgs", ignore_result=True, soft_time_limit=1800)
def purge_deleted_orgs() -> list[str]:
    return run_async(maintenance.purge_deleted_orgs())
