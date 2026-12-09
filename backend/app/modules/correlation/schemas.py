from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class CorrelationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    incident_id: uuid.UUID
    status: str
    trigger: str
    requested_by: uuid.UUID | None
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    window_start: datetime
    window_end: datetime
    onset_at: datetime | None
    services_considered: list[str]
    gaps: list[dict[str, Any]]
    contradictions: list[dict[str, Any]]
    candidate_causes: list[dict[str, Any]]
    timeline: list[dict[str, Any]]
    stats: dict[str, Any]
    sufficiency: dict[str, Any]
    error: str | None
