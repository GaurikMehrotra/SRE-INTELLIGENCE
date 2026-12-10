"""Celery application: queues, routing and beat schedule."""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab
from kombu import Queue

import app.models  # noqa: F401  (register every mapper)
from app.core.config import get_settings

s = get_settings()

celery_app = Celery("sentinel", broker=s.celery_broker_url, backend=s.celery_result_backend)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
    task_default_queue="maintenance",
    task_queues=[
        Queue(q) for q in ("detection", "correlation", "ai", "actions", "maintenance", "evaluation")
    ],
    task_routes={
        "sentinel.detection.*": {"queue": "detection"},
        "sentinel.correlation.*": {"queue": "correlation"},
        "sentinel.ai.*": {"queue": "ai"},
        "sentinel.actions.*": {"queue": "actions"},
        "sentinel.maintenance.*": {"queue": "maintenance"},
        "sentinel.evaluation.*": {"queue": "evaluation"},
    },
    broker_connection_retry_on_startup=True,
    imports=[
        "app.workers.runtime",
        "app.workers.tasks_maintenance",
        "app.workers.tasks_services",
        "app.workers.tasks_incidents",
        "app.workers.tasks_ai_actions",
        "app.workers.tasks_evaluation",
    ],
    beat_schedule={
        "evaluate-rules": {
            "task": "sentinel.detection.evaluate_rules",
            "schedule": float(s.detection_interval_seconds),
        },
        "check-escalations": {"task": "sentinel.detection.check_escalations", "schedule": 60.0},
        "refresh-health": {
            "task": "sentinel.detection.refresh_health",
            "schedule": float(s.health_snapshot_interval_seconds),
        },
        "purge-retention": {
            "task": "sentinel.maintenance.purge_retention",
            "schedule": crontab(hour=3, minute=17),
        },
        "purge-deleted-orgs": {
            "task": "sentinel.maintenance.purge_deleted_orgs",
            "schedule": crontab(hour=3, minute=47),
        },
        "discover-dependencies": {
            "task": "sentinel.correlation.discover_dependencies",
            "schedule": float(s.dependency_discovery_interval_seconds),
        },
    },
)
