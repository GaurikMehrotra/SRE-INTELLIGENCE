"""Default alert rules installed for every new organisation (editable afterwards)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.alerts.models import AlertRule

DEFAULT_RULES: list[dict] = [
    {
        "name": "High error rate",
        "signal": "error_rate",
        "comparator": "gt",
        "threshold": 0.05,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-2",
        "description": "More than 5% of requests return 5xx for at least 1 minute.",
    },
    {
        "name": "Low availability",
        "signal": "availability",
        "comparator": "lt",
        "threshold": 0.95,
        "window_seconds": 120,
        "for_seconds": 60,
        "severity": "SEV-2",
        "description": "Availability below 95% over a 2 minute window.",
    },
    {
        "name": "Slow responses (p95)",
        "signal": "latency_p95",
        "comparator": "gt",
        "threshold": 1.0,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-3",
        "description": "p95 latency above 1 second for at least 1 minute.",
    },
    {
        "name": "Very slow responses (p99)",
        "signal": "latency_p99",
        "comparator": "gt",
        "threshold": 3.0,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-3",
        "description": "p99 latency above 3 seconds.",
    },
    {
        "name": "CPU saturation",
        "signal": "cpu_usage",
        "comparator": "gt",
        "threshold": 0.85,
        "window_seconds": 60,
        "for_seconds": 90,
        "severity": "SEV-3",
        "description": "Process CPU above 85% of one core for 90 seconds.",
    },
    {
        "name": "Memory pressure",
        "signal": "memory_utilization",
        "comparator": "gt",
        "threshold": 0.85,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-3",
        "description": "Resident memory above 85% of the configured limit.",
    },
    {
        "name": "Dependency failures",
        "signal": "dependency_error_rate",
        "comparator": "gt",
        "threshold": 0.2,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-2",
        "description": "More than 20% of calls to a downstream dependency fail.",
    },
    {
        "name": "Database connection saturation",
        "signal": "db_connections_saturation",
        "comparator": "gt",
        "threshold": 0.9,
        "window_seconds": 60,
        "for_seconds": 60,
        "severity": "SEV-2",
        "description": "More than 90% of the database pool is in use.",
    },
    {
        "name": "Queue backlog",
        "signal": "queue_depth",
        "comparator": "gt",
        "threshold": 200,
        "window_seconds": 60,
        "for_seconds": 120,
        "severity": "SEV-3",
        "description": "More than 200 messages waiting for 2 minutes.",
    },
]


async def install_default_rules(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    for rule in DEFAULT_RULES:
        db.add(
            AlertRule(
                org_id=org_id,
                created_by=user_id,
                auto_create_incident=True,
                labels={"default": "true"},
                **rule,
            )
        )
