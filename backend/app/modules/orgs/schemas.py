from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.rbac import Role

Severity = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]


class OrgCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")


class OrgUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class OrgOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    telemetry_tenant: str
    plan: str
    status: str
    settings: dict
    created_at: datetime
    deletion_requested_at: datetime | None
    role: str | None = None
    permissions: list[str] = []


class IncidentPolicy(BaseModel):
    auto_create_min_severity: Severity = "SEV-3"
    grouping_window_minutes: int = Field(15, ge=1, le=240)
    ack_timeout_minutes: int = Field(15, ge=1, le=1440)
    require_postmortem_severities: list[Severity] = ["SEV-1", "SEV-2"]
    allow_self_approval: bool = False
    auto_correlate: bool = True


class AlertPolicy(BaseModel):
    resolve_after_evaluations: int = Field(2, ge=1, le=20)
    no_data_evaluations: int = Field(3, ge=1, le=50)


class PoliciesOut(BaseModel):
    incident_policy: IncidentPolicy
    alert_policy: AlertPolicy


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    role_label: str
    joined_at: datetime
    last_login_at: datetime | None
    teams: list[str]


class MemberUpdate(BaseModel):
    role: Role


class InvitationCreate(BaseModel):
    email: EmailStr
    role: Role = Role.ENGINEER


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    invited_by_name: str | None
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    status: str


class InvitationPreview(BaseModel):
    org_name: str
    org_slug: str
    email: str
    role: str
    expires_at: datetime
    status: str


class InvitationCreated(InvitationOut):
    accept_url: str


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class TeamMemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str


class TeamOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str
    created_at: datetime
    members: list[TeamMemberOut]
    service_count: int


class TeamMemberAdd(BaseModel):
    user_id: uuid.UUID
