from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ActionProposal(BaseModel):
    action_type: str = Field(max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    incident_id: uuid.UUID | None = None
    justification: str = Field("", max_length=4000)
    ai_analysis_id: uuid.UUID | None = None  # set when promoting an AI recommended check


class ReviewIn(BaseModel):
    comment: str = Field("", max_length=4000)


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    incident_id: uuid.UUID | None
    action_type: str
    category: str
    mode: str
    risk_level: str
    params: dict[str, Any]
    status: str
    justification: str
    proposed_by_type: str
    proposed_by: uuid.UUID | None
    proposed_by_label: str
    ai_analysis_id: uuid.UUID | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_comment: str | None
    executed_by: uuid.UUID | None
    started_at: datetime | None
    completed_at: datetime | None
    result: dict[str, Any]
    outcome_summary: str
    error: str | None
    evidence_id: uuid.UUID | None
    created_at: datetime
    can_approve: bool = False
