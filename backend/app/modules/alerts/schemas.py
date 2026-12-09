from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.telemetry.catalog import SIGNALS

Severity = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
Comparator = Literal["gt", "gte", "lt", "lte"]


class AlertRuleIn(BaseModel):
    name: str = Field(min_length=3, max_length=160)
    description: str = Field("", max_length=4000)
    enabled: bool = True
    service_id: uuid.UUID | None = None
    signal: str
    comparator: Comparator = "gt"
    threshold: float
    window_seconds: int = Field(60, ge=30, le=3600)
    for_seconds: int = Field(60, ge=0, le=3600)
    severity: Severity = "SEV-3"
    auto_create_incident: bool = True
    alert_on_no_data: bool = False
    labels: dict[str, str] = Field(default_factory=dict)

    @field_validator("signal")
    @classmethod
    def _signal(cls, v: str) -> str:
        if v not in SIGNALS:
            raise ValueError(f"unknown signal; choose one of {sorted(SIGNALS)}")
        return v


class AlertRuleUpdate(BaseModel):
    name: str | None = Field(None, min_length=3, max_length=160)
    description: str | None = Field(None, max_length=4000)
    enabled: bool | None = None
    service_id: uuid.UUID | None = None
    signal: str | None = None
    comparator: Comparator | None = None
    threshold: float | None = None
    window_seconds: int | None = Field(None, ge=30, le=3600)
    for_seconds: int | None = Field(None, ge=0, le=3600)
    severity: Severity | None = None
    auto_create_incident: bool | None = None
    alert_on_no_data: bool | None = None
    labels: dict[str, str] | None = None

    @field_validator("signal")
    @classmethod
    def _signal(cls, v: str | None) -> str | None:
        if v is not None and v not in SIGNALS:
            raise ValueError("unknown signal")
        return v


class RuleStateOut(BaseModel):
    service_id: uuid.UUID
    service_name: str
    state: str
    last_value: float | None
    pending_since: datetime | None
    firing_since: datetime | None
    last_evaluated_at: datetime | None


class AlertRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str
    enabled: bool
    service_id: uuid.UUID | None
    service_name: str | None = None
    signal: str
    comparator: str
    threshold: float
    window_seconds: int
    for_seconds: int
    severity: str
    auto_create_incident: bool
    alert_on_no_data: bool
    labels: dict[str, Any]
    last_evaluated_at: datetime | None
    created_at: datetime
    updated_at: datetime
    promql: str | None = None
    states: list[RuleStateOut] = Field(default_factory=list)


class PreviewPoint(BaseModel):
    service: str
    value: float | None
    breach: bool


class RulePreview(BaseModel):
    promql: str
    evaluated_at: datetime
    results: list[PreviewPoint]
    telemetry_available: bool
    detail: str | None = None


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    fingerprint: str
    rule_id: uuid.UUID | None
    source: str
    status: str
    severity: str
    base_severity: str
    severity_reasons: list[str]
    title: str
    description: str
    service_id: uuid.UUID | None
    service_name: str | None = None
    signal: str | None
    value: float | None
    threshold: float | None
    labels: dict[str, Any]
    annotations: dict[str, Any]
    starts_at: datetime
    last_seen_at: datetime
    ends_at: datetime | None
    received_at: datetime
    occurrence_count: int
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    suppressed_until: datetime | None
    incident_id: uuid.UUID | None
    incident_number: int | None = None
    group_key: str | None


class ManualAlertIn(BaseModel):
    """Manually raised alert (``manual``) or a clearly labelled simulated alert (``simulated``) for drills."""

    title: str = Field(min_length=3, max_length=300)
    description: str = Field("", max_length=8000)
    severity: Severity = "SEV-3"
    service_id: uuid.UUID | None = None
    simulated: bool = False
    auto_create_incident: bool = True
    labels: dict[str, str] = Field(default_factory=dict)


class SuppressIn(BaseModel):
    minutes: int = Field(60, ge=5, le=7 * 24 * 60)
    reason: str = Field(min_length=3, max_length=2000)


class ResolveIn(BaseModel):
    reason: str = Field("", max_length=2000)


# --- inbound webhooks -----------------------------------------------------------------------------------
class AlertmanagerAlert(BaseModel):
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    generatorURL: str | None = None
    fingerprint: str | None = None


class AlertmanagerPayload(BaseModel):
    version: str | None = None
    status: str | None = None
    receiver: str | None = None
    alerts: list[AlertmanagerAlert] = Field(max_length=500)


class GenericAlertIn(BaseModel):
    """Generic JSON alert for any tool (docs/architecture/INTEGRATIONS.md)."""

    title: str = Field(min_length=3, max_length=300)
    status: Literal["firing", "resolved"] = "firing"
    severity: str = "warning"
    service: str | None = Field(None, max_length=120)
    description: str = Field("", max_length=8000)
    dedup_key: str | None = Field(None, max_length=200)
    labels: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    auto_create_incident: bool = True


class GenericAlertBatch(BaseModel):
    alerts: list[GenericAlertIn] = Field(min_length=1, max_length=200)


class IngestResult(BaseModel):
    received: int
    created: int
    deduplicated: int
    resolved: int
    ignored: int
    incidents: list[uuid.UUID]
