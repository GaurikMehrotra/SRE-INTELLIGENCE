from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TenantMixin, TimestampMixin

DEFAULT_ORG_SETTINGS: dict[str, Any] = {
    "timezone": "UTC",
    "incident_policy": {
        "auto_create_min_severity": "SEV-3",
        "grouping_window_minutes": 15,
        "ack_timeout_minutes": 15,
        "require_postmortem_severities": ["SEV-1", "SEV-2"],
        "allow_self_approval": False,
        "auto_correlate": True,
    },
    "alert_policy": {
        "resolve_after_evaluations": 2,
        "no_data_evaluations": 3,
    },
}


class Organization(IdMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    telemetry_tenant: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(32), nullable=False, default="team")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Membership(IdMixin, TimestampMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)


class Invitation(IdMixin, TimestampMixin, Base):
    __tablename__ = "invitations"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Team(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("org_id", "slug"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class TeamMember(IdMixin, TenantMixin, Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"),)

    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OrgQuota(TenantMixin, Base):
    __tablename__ = "org_quotas"

    org_id: Mapped[uuid.UUID] = mapped_column(  # type: ignore[assignment]
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    max_services: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_members: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    max_alert_rules: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    max_api_keys: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    ai_monthly_token_budget: Mapped[int] = mapped_column(BigInteger, nullable=False, default=2_000_000)
    ai_monthly_cost_budget_usd: Mapped[float] = mapped_column(Float, nullable=False, default=25.0)
    ai_max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2000)
    api_rate_limit_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=1200)
    telemetry_max_range_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    telemetry_max_log_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    telemetry_max_traces: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RetentionPolicy(TenantMixin, Base):
    __tablename__ = "retention_policies"

    org_id: Mapped[uuid.UUID] = mapped_column(  # type: ignore[assignment]
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    incidents_days: Mapped[int] = mapped_column(Integer, nullable=False, default=730)
    evidence_snapshot_days: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    alerts_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    ai_requests_days: Mapped[int] = mapped_column(Integer, nullable=False, default=365)
    audit_days: Mapped[int] = mapped_column(Integer, nullable=False, default=365)
    health_snapshots_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    evaluation_days: Mapped[int] = mapped_column(Integer, nullable=False, default=365)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_purge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrgCounter(TenantMixin, Base):
    __tablename__ = "org_counters"

    org_id: Mapped[uuid.UUID] = mapped_column(  # type: ignore[assignment]
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class FeatureFlag(Base):
    __tablename__ = "feature_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class OrgFeatureFlag(TenantMixin, Base):
    __tablename__ = "org_feature_flags"

    org_id: Mapped[uuid.UUID] = mapped_column(  # type: ignore[assignment]
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(ForeignKey("feature_flags.key", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
