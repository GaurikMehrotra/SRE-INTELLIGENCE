"""Single entry point for every alert source: dedup → severity → grouping/incident creation.

Sources: SENTINEL's detection engine, Alertmanager, generic webhooks, manual and simulated alerts.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import ALERTS_INGESTED
from app.core.redaction import redact_text, redact_value
from app.modules.alerts import severity as sev
from app.modules.alerts.fingerprint import fingerprint
from app.modules.alerts.models import Alert
from app.modules.orgs.models import Organization
from app.modules.services.models import Service


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class AlertSignal:
    source: str
    key: str  # rule id or alertname / dedup key
    title: str
    base_severity: str
    description: str = ""
    service_id: uuid.UUID | None = None
    service_name: str | None = None
    rule_id: uuid.UUID | None = None
    signal: str | None = None
    value: float | None = None
    threshold: float | None = None
    comparator: str | None = None
    labels: dict[str, Any] = field(default_factory=dict)
    annotations: dict[str, Any] = field(default_factory=dict)
    starts_at: datetime | None = None
    auto_incident: bool = True


@dataclass
class Outcome:
    alert: Alert
    created: bool
    incident_id: uuid.UUID | None


async def _resolve_service(db: AsyncSession, org_id: uuid.UUID, sig: AlertSignal) -> Service | None:
    if sig.service_id:
        svc = await db.get(Service, sig.service_id)
        return svc if svc is not None and svc.org_id == org_id else None
    if sig.service_name:
        return (
            await db.execute(
                select(Service).where(Service.org_id == org_id, Service.name == sig.service_name)
            )
        ).scalar_one_or_none()
    return None


async def _open_by_fingerprint(db: AsyncSession, org_id: uuid.UUID, fp: str) -> Alert | None:
    return (
        await db.execute(
            select(Alert).where(Alert.org_id == org_id, Alert.fingerprint == fp, Alert.status != "resolved")
        )
    ).scalar_one_or_none()


async def ingest(db: AsyncSession, org: Organization, sig: AlertSignal) -> Outcome:
    from app.modules.incidents import service as incidents
    from app.modules.services import service as services

    t = now()
    svc = await _resolve_service(db, org.id, sig)
    service_label = svc.name if svc else sig.service_name
    labels = {**{k: str(v) for k, v in sig.labels.items()}}
    if service_label:
        labels.setdefault("service", service_label)
    fp = fingerprint(org.id, sig.source, sig.key, service_label, labels)

    existing = await _open_by_fingerprint(db, org.id, fp)
    if existing is not None:
        existing.last_seen_at = t
        existing.occurrence_count += 1
        if sig.value is not None:
            existing.value = sig.value
        if existing.status == "suppressed" and existing.suppressed_until and existing.suppressed_until <= t:
            existing.status = "firing"
            existing.suppressed_until = None
        ALERTS_INGESTED.labels(sig.source, "deduplicated").inc()
        return Outcome(existing, False, existing.incident_id)

    impacted = 0
    if svc is not None:
        impacted = len((await services.blast_radius(db, org.id, svc.id)).upstream_impact)
    result = sev.classify(
        sev.SeverityInput(
            base=sig.base_severity,
            tier=svc.tier if svc else None,
            signal=sig.signal,
            value=sig.value,
            threshold=sig.threshold,
            comparator=sig.comparator,
            impacted_services=impacted,
        )
    )
    alert = Alert(
        org_id=org.id,
        fingerprint=fp,
        rule_id=sig.rule_id,
        source=sig.source,
        status="firing",
        severity=result.severity,
        base_severity=result.base,
        severity_reasons=result.reasons,
        title=redact_text(sig.title)[:300],
        description=redact_text(sig.description),
        service_id=svc.id if svc else None,
        signal=sig.signal,
        value=sig.value,
        threshold=sig.threshold,
        labels=redact_value(labels),
        annotations=redact_value({k: str(v) for k, v in sig.annotations.items()}),
        starts_at=min(sig.starts_at or t, t),
        last_seen_at=t,
        received_at=t,
    )
    try:
        async with db.begin_nested():
            db.add(alert)
            await db.flush()
    except IntegrityError:
        # A concurrent delivery created the same open alert first: treat as a duplicate.
        dup = await _open_by_fingerprint(db, org.id, fp)
        if dup is None:
            raise
        dup.last_seen_at = t
        dup.occurrence_count += 1
        ALERTS_INGESTED.labels(sig.source, "deduplicated").inc()
        return Outcome(dup, False, dup.incident_id)
    ALERTS_INGESTED.labels(sig.source, "created").inc()
    inc = await incidents.group_alert(db, org, alert, auto_incident=sig.auto_incident)
    return Outcome(alert, True, inc.id if inc else None)


async def resolve(
    db: AsyncSession,
    alert: Alert,
    *,
    at: datetime | None = None,
    by: uuid.UUID | None = None,
    reason: str = "",
) -> bool:
    if alert.status == "resolved":
        return False
    from app.modules.incidents import service as incidents
    from app.modules.incidents.models import Incident

    t = at or now()
    alert.status = "resolved"
    alert.resolved_at = t
    alert.ends_at = t
    alert.resolved_by = by
    if alert.incident_id:
        inc = await db.get(Incident, alert.incident_id)
        if inc is not None and inc.status != "closed":
            who = "manually" if by else "telemetry cleared"
            await incidents.add_event(
                db,
                inc,
                "alert_resolved",
                f"Alert resolved ({who}): {alert.title}" + (f" — {reason}" if reason else ""),
                data={"alert_id": str(alert.id)},
                occurred_at=t,
            )
    ALERTS_INGESTED.labels(alert.source, "resolved").inc()
    return True


async def resolve_by_signal(
    db: AsyncSession, org: Organization, sig: AlertSignal, at: datetime | None = None
) -> Alert | None:
    svc = await _resolve_service(db, org.id, sig)
    service_label = svc.name if svc else sig.service_name
    labels = {k: str(v) for k, v in sig.labels.items()}
    if service_label:
        labels.setdefault("service", service_label)
    alert = await _open_by_fingerprint(
        db, org.id, fingerprint(org.id, sig.source, sig.key, service_label, labels)
    )
    if alert is not None:
        await resolve(db, alert, at=at)
    return alert
