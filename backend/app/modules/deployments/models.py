from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TenantMixin, TimestampMixin

DEPLOYMENT_STATUSES = ("started", "succeeded", "failed", "rolled_back")


class Deployment(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "deployments"
    __table_args__ = (
        UniqueConstraint("org_id", "external_id"),
        Index("ix_deployments_org_started", "org_id", "started_at"),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_version: Mapped[str | None] = mapped_column(String(64))
    environment: Mapped[str] = mapped_column(String(64), nullable=False, default="production")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="succeeded")
    deployed_by: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="api")  # webhook|api|manual|demo
    external_id: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
