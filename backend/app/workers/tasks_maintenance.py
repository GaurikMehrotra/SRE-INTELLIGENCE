"""Maintenance queue: email delivery, retention purge, exports, deletion purge, integration checks."""

from __future__ import annotations

import smtplib

from app.core.email import send_email_sync
from app.workers.celery_app import celery_app


@celery_app.task(
    name="sentinel.maintenance.send_email",
    autoretry_for=(smtplib.SMTPException, OSError),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=5,
)
def send_email(to: str, subject: str, text: str) -> None:
    send_email_sync(to, subject, text)
