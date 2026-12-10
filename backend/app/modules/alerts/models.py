from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TenantMixin, TimestampMixin

SEVERITIES = ("SEV-1", "SEV-2", "SEV-3", "SEV-4")
ALERT_STATUSES = ("firing", "acknowledged", "resolved", "suppressed")
ALERT_SOURCES = ("sentinel_rules", "alertmanager", "webhook", "manual", "simulated")


class AlertRule(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "alert_rules"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    signal: Mapped[str] = mapped_column(String(48), nullable=False)
    comparator: Mapped[str] = mapped_column(String(8), nullable=False, default="gt")
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    for_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    severity: Mapped[str] = mapped_column(String(8), nullable=False, default="SEV-3")
    auto_create_incident: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    alert_on_no_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AlertRuleState(IdMixin, TenantMixin, Base):
    __tablename__ = "alert_rule_states"
    __table_args__ = (Index("uq_alert_rule_states_rule_service", "rule_id", "service_id", unique=True),)

    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"))
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")  # ok | pending | firing
    pending_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    firing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clear_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    no_data_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_value: Mapped[float | None] = mapped_column(Float)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id", ondelete="SET NULL"))


class Alert(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index(
            "uq_alerts_open_fingerprint",
            "org_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("status <> 'resolved'"),
        ),
        Index("ix_alerts_org_status_seen", "org_id", "status", "last_seen_at"),
    )

    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alert_rules.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="firing")
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    base_severity: Mapped[str] = mapped_column(String(8), nullable=False)
    severity_reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"), index=True
    )
    signal: Mapped[str | None] = mapped_column(String(48))
    value: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[float | None] = mapped_column(Float)
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    suppressed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    group_key: Mapped[str | None] = mapped_column(String(100))
