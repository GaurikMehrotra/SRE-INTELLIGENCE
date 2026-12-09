from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TenantMixin, TimestampMixin

SERVICE_KINDS = ("application", "database", "external_api", "queue", "cache", "gateway")
HEALTH_STATES = ("healthy", "degraded", "down", "unknown")


class Service(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "services"
    __table_args__ = (UniqueConstraint("org_id", "name"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)  # matches telemetry service.name
    display_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="application")
    tier: Mapped[int] = mapped_column(Integer, nullable=False, default=3)  # 1 = most critical
    environment: Mapped[str] = mapped_column(String(64), nullable=False, default="production")
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), index=True)
    repository_url: Mapped[str | None] = mapped_column(String(500))
    dashboard_url: Mapped[str | None] = mapped_column(String(500))
    health_url: Mapped[str | None] = mapped_column(String(500))
    is_sandbox: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    discovered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    status_reason: Mapped[str | None] = mapped_column(Text)
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_version: Mapped[str | None] = mapped_column(String(64))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ServiceDependency(IdMixin, TimestampMixin, TenantMixin, Base):
    """Directed edge: ``source`` calls ``target``."""

    __tablename__ = "service_dependencies"
    __table_args__ = (UniqueConstraint("org_id", "source_service_id", "target_service_id"),)

    source_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    target_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="http")
    discovered_from: Mapped[str] = mapped_column(
        String(32), nullable=False, default="trace"
    )  # trace | manual
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rate: Mapped[float | None] = mapped_column(Float)
    p95_ms: Mapped[float | None] = mapped_column(Float)
    health: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    health_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DependencyChange(IdMixin, TenantMixin, Base):
    __tablename__ = "dependency_changes"
    __table_args__ = (Index("ix_dependency_changes_org_detected", "org_id", "detected_at"),)

    source_service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    target_service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    change: Mapped[str] = mapped_column(String(16), nullable=False)  # added | removed | reactivated
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class ServiceHealthSnapshot(IdMixin, TenantMixin, Base):
    __tablename__ = "service_health_snapshots"
    __table_args__ = (Index("ix_health_snapshots_service_captured", "service_id", "captured_at"),)

    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    request_rate: Mapped[float | None] = mapped_column(Float)
    error_rate: Mapped[float | None] = mapped_column(Float)
    p95_ms: Mapped[float | None] = mapped_column(Float)
    cpu: Mapped[float | None] = mapped_column(Float)
    memory_bytes: Mapped[float | None] = mapped_column(Float)
