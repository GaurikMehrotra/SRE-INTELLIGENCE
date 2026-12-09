"""Outbound email (SMTP). Sent from the maintenance worker queue with retries."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

import structlog

from app.core.config import get_settings

log = structlog.get_logger(__name__)


def send_email_sync(to: str, subject: str, text: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_username and s.smtp_password:
            smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
        smtp.send_message(msg)
    log.info("email_sent", subject=subject)


def enqueue_email(to: str, subject: str, text: str) -> None:
    """Queue an email; never raises into the request path."""
    try:
        from app.workers.tasks_maintenance import send_email

        send_email.delay(to, subject, text)
    except Exception as exc:  # pragma: no cover - broker outage
        log.error("email_enqueue_failed", error=str(exc), subject=subject)
