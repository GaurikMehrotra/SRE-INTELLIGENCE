from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
Status = Literal[
    "triggered", "acknowledged", "investigating", "identified", "monitoring", "resolved", "closed"
]


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field("", max_length=20000)
    severity: Severity = "SEV-3"
    service_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    commander_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    started_at: datetime | None = None
    customer_impact: bool = False
    labels: dict[str, str] = Field(default_factory=dict)


class IncidentUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=300)
    description: str | None = Field(None, max_length=20000)
    customer_impact: bool | None = None
    impact_summary: str | None = Field(None, max_length=20000)
    root_cause_summary: str | None = Field(None, max_length=20000)
    team_id: uuid.UUID | None = None
    labels: dict[str, str] | None = None


class StatusChange(BaseModel):
    status: Status
    reason: str = Field("", max_length=4000)
    resolution_summary: str | None = Field(None, max_length=20000)


class SeverityChange(BaseModel):
    severity: Severity
    reason: str = Field(min_length=3, max_length=2000)


class PersonChange(BaseModel):
    user_id: uuid.UUID | None


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class HandoverIn(BaseModel):
    to_user_id: uuid.UUID
    summary: str = Field(min_length=10, max_length=20000)


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    kind: Literal["note", "finding", "handover"] = "note"
    pinned: bool = False
    evidence_refs: list[str] = Field(default_factory=list, max_length=50)


class NoteUpdate(BaseModel):
    body: str | None = Field(None, min_length=1, max_length=20000)
    pinned: bool | None = None


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    body: str
    pinned: bool
    evidence_refs: list[str]
    author_id: uuid.UUID | None
    author_label: str = ""
    created_at: datetime
    updated_at: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    occurred_at: datetime
    recorded_at: datetime
    kind: str
    actor_type: str
    actor_label: str
    summary: str
    data: dict[str, Any]


class EvidenceIn(BaseModel):
    """Manually attached evidence (e.g. a log line or trace an engineer found)."""

    kind: Literal["metric", "log", "trace", "deployment", "alert", "note", "dependency", "other"]
    title: str = Field(min_length=3, max_length=400)
    summary: str = Field("", max_length=8000)
    service_id: uuid.UUID | None = None
    occurred_at: datetime | None = None
    query: dict[str, Any] = Field(default_factory=dict)
    data: dict[str, Any] = Field(default_factory=dict)
    pinned: bool = True


class EvidenceUpdate(BaseModel):
    pinned: bool | None = None
    flags: list[Literal["irrelevant", "misleading", "key"]] | None = None


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    ref: str
    kind: str
    source: str
    title: str
    summary: str
    service_id: uuid.UUID | None
    service_name: str | None = None
    occurred_at: datetime | None
    window_start: datetime | None
    window_end: datetime | None
    query: dict[str, Any]
    data: dict[str, Any]
    score: float
    is_anomalous: bool
    flags: list[str]
    pinned: bool
    added_by_type: str
    collected_at: datetime
    snapshot_purged: bool


class IncidentServiceOut(BaseModel):
    service_id: uuid.UUID
    name: str
    display_name: str
    tier: int
    status: str
    role: str


class IncidentServiceIn(BaseModel):
    service_id: uuid.UUID
    role: Literal["primary", "impacted", "suspected"] = "impacted"


class AlertBrief(BaseModel):
    id: uuid.UUID
    title: str
    severity: str
    status: str
    service_name: str | None
    starts_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    source: str


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    number: int
    title: str
    description: str
    severity: str
    status: str
    source: str
    owner_id: uuid.UUID | None
    owner_label: str | None = None
    commander_id: uuid.UUID | None
    commander_label: str | None = None
    team_id: uuid.UUID | None
    started_at: datetime
    detected_at: datetime
    acknowledged_at: datetime | None
    identified_at: datetime | None
    mitigated_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    last_activity_at: datetime
    escalation_level: int
    customer_impact: bool
    impact_summary: str
    resolution_summary: str
    root_cause_summary: str
    labels: dict[str, Any]
    services: list[IncidentServiceOut] = Field(default_factory=list)
    alert_count: int = 0
    created_at: datetime


class IncidentDetail(IncidentOut):
    alerts: list[AlertBrief] = Field(default_factory=list)
    allowed_transitions: list[str] = Field(default_factory=list)
    metrics: dict[str, float | None] = Field(default_factory=dict)  # MTTA/MTTR seconds
    has_postmortem: bool = False


class RelatedIncident(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    severity: str
    status: str
    started_at: datetime
    score: float
    reasons: list[str]
    linked: bool


class RelatedLinkIn(BaseModel):
    related_incident_id: uuid.UUID
    reason: str = Field("", max_length=2000)
