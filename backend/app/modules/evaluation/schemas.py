from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ScenarioSummary(BaseModel):
    id: str
    title: str
    category: str
    description: str
    chaos_scenario: str | None
    tags: list[str]
    should_abstain: bool
    root_cause_service: str | None


class DatasetOut(BaseModel):
    version: str
    title: str
    description: str
    created: str
    scenarios: list[ScenarioSummary]


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version: str = Field("v1", max_length=32)
    scenario_ids: list[str] = Field(default_factory=list, max_length=100)  # empty = whole dataset
    mode: Literal["replay", "live"] = "replay"
    include_ai: bool = False
    notes: str = Field("", max_length=2000)


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scenario_id: str
    category: str
    status: str
    metrics: dict[str, Any]
    details: dict[str, Any]
    incident_id: uuid.UUID | None
    started_at: datetime
    finished_at: datetime | None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    dataset_version: str
    scenario_ids: list[str]
    status: str
    config: dict[str, Any]
    summary: dict[str, Any]
    notes: str
    error: str | None
    triggered_by: uuid.UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunDetail(RunOut):
    results: list[ResultOut]


class MetricDelta(BaseModel):
    metric: str
    label: str
    base: float | None
    target: float | None
    delta: float | None
    verdict: str


class ScenarioChange(BaseModel):
    scenario_id: str
    base: str | None
    target: str | None


class Comparison(BaseModel):
    base: RunOut
    target: RunOut
    metrics: list[MetricDelta]
    scenarios: list[ScenarioChange]


class MetricDefinition(BaseModel):
    key: str
    label: str
    aggregation: str
    higher_is_better: bool
