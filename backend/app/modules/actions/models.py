from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TenantMixin, TimestampMixin

ACTION_STATUSES = (
    "pending_approval",
    "approved",
    "rejected",
    "executing",
    "succeeded",
    "failed",
    "cancelled",
)


class ActionRequest(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "action_requests"
    __table_args__ = (Index("ix_action_requests_org_status", "org_id", "status", "created_at"),)

    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)  # diagnostic | remediation
    mode: Mapped[str] = mapped_column(String(16), nullable=False)  # read_only | simulate | sandbox
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="low")
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False, default="")
    proposed_by_type: Mapped[str] = mapped_column(String(16), nullable=False)  # user | ai | api_key
    proposed_by: Mapped[uuid.UUID | None] = mapped_column()
    proposed_by_label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    ai_analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_analyses.id", ondelete="SET NULL")
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comment: Mapped[str | None] = mapped_column(Text)
    executed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    outcome_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error: Mapped[str | None] = mapped_column(Text)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incident_evidence.id", ondelete="SET NULL")
    )
