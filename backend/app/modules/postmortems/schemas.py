from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PostmortemCreate(BaseModel):
    use_ai: bool = False


class TimelineItem(BaseModel):
    at: datetime
    description: str = Field(max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list)
    source: str = "manual"


class HypothesisItem(BaseModel):
    statement: str = Field(max_length=1000)
    confidence: Literal["low", "medium", "high"] = "low"
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    reasoning: str = Field("", max_length=2000)
    category: str = "unknown"
    source: str = "deterministic"


class PostmortemUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=300)
    summary: str | None = Field(None, max_length=20000)
    impact: str | None = Field(None, max_length=20000)
    timeline: list[TimelineItem] | None = Field(None, max_length=300)
    root_cause_hypotheses: list[HypothesisItem] | None = Field(None, max_length=20)
    confirmed_cause: str | None = Field(None, max_length=20000)
    contributing_factors: list[str] | None = Field(None, max_length=50)
    resolution: str | None = Field(None, max_length=20000)
    lessons_learned: list[str] | None = Field(None, max_length=50)
    detection_gaps: list[str] | None = Field(None, max_length=50)


class ReviewIn(BaseModel):
    decision: Literal["approved", "changes_requested"]
    comment: str = Field("", max_length=8000)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    reviewer_id: uuid.UUID | None
    reviewer_label: str = ""
    decision: str
    comment: str
    version: int
    created_at: datetime


class FollowUpIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field("", max_length=8000)
    incident_id: uuid.UUID | None = None
    postmortem_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    due_date: date | None = None
    priority: Literal["P1", "P2", "P3", "P4"] = "P2"
    external_url: str | None = Field(None, max_length=500, pattern=r"^https?://")


class FollowUpUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=300)
    description: str | None = Field(None, max_length=8000)
    owner_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    due_date: date | None = None
    priority: Literal["P1", "P2", "P3", "P4"] | None = None
    status: Literal["open", "in_progress", "done", "cancelled"] | None = None
    external_url: str | None = Field(None, max_length=500, pattern=r"^https?://")


class FollowUpOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    incident_id: uuid.UUID | None
    incident_number: int | None = None
    postmortem_id: uuid.UUID | None
    title: str
    description: str
    owner_id: uuid.UUID | None
    owner_label: str | None = None
    team_id: uuid.UUID | None
    due_date: date | None
    priority: str
    status: str
    external_url: str | None
    created_at: datetime
    completed_at: datetime | None
    overdue: bool = False


class PostmortemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    incident_id: uuid.UUID
    incident_number: int | None = None
    incident_severity: str | None = None
    title: str
    status: str
    summary: str
    impact: str
    timeline: list[dict[str, Any]]
    root_cause_hypotheses: list[dict[str, Any]]
    confirmed_cause: str
    contributing_factors: list[str]
    resolution: str
    lessons_learned: list[str]
    detection_gaps: list[str]
    evidence_refs: list[str]
    ai_generated: bool
    ai_analysis_id: uuid.UUID | None
    author_id: uuid.UUID | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    published_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    reviews: list[ReviewOut] = Field(default_factory=list)
    follow_ups: list[FollowUpOut] = Field(default_factory=list)
