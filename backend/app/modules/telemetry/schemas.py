"""Structured telemetry query specs shared by explorers, diagnostics, AI suggestions and correlation."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.telemetry.catalog import NAME_RE, SIGNALS

HEX32 = re.compile(r"^[0-9a-f]{32}$")
REQUEST_ID = re.compile(r"^[A-Za-z0-9_.-]{4,64}$")
SEVERITIES = ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")


def _now() -> datetime:
    return datetime.now(UTC)


class _TimeRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: datetime | None = None
    end: datetime | None = None
    services: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("services")
    @classmethod
    def _names(cls, v: list[str]) -> list[str]:
        for name in v:
            if not NAME_RE.match(name):
                raise ValueError(f"invalid service name {name!r}")
        return sorted(set(v))

    @model_validator(mode="after")
    def _range(self) -> Any:
        end = (self.end or _now()).astimezone(UTC)
        start = (self.start or end - timedelta(minutes=30)).astimezone(UTC)
        if start >= end:
            raise ValueError("start must be before end")
        self.start, self.end = start, end
        return self


class MetricQuery(_TimeRange):
    signal: str
    step_seconds: int = Field(30, ge=5, le=3600)
    window_seconds: int = Field(60, ge=30, le=3600)

    @field_validator("signal")
    @classmethod
    def _signal(cls, v: str) -> str:
        if v not in SIGNALS:
            raise ValueError(f"unknown signal {v!r}; see /telemetry/catalog")
        return v


class LogQuery(_TimeRange):
    severities: list[Literal["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]] = Field(
        default_factory=list
    )
    text: str | None = Field(default=None, max_length=200)
    trace_id: str | None = None
    request_id: str | None = None
    limit: int = Field(100, ge=1, le=500)
    direction: Literal["backward", "forward"] = "backward"

    @field_validator("trace_id")
    @classmethod
    def _trace(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.lower()
        if not HEX32.match(v):
            raise ValueError("trace_id must be 32 hex characters")
        return v

    @field_validator("request_id")
    @classmethod
    def _req(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not REQUEST_ID.match(v):
            raise ValueError("invalid request_id")
        return v


class TraceQuery(_TimeRange):
    status: Literal["any", "error", "ok"] = "any"
    min_duration_ms: int | None = Field(default=None, ge=0, le=600_000)
    route: str | None = Field(default=None, max_length=200, pattern=r"^/[A-Za-z0-9_{}/.-]*$")
    limit: int = Field(20, ge=1, le=50)


class SeriesPoint(BaseModel):
    t: float
    v: float | None


class Series(BaseModel):
    labels: dict[str, str]
    points: list[SeriesPoint]


class MetricResult(BaseModel):
    signal: str
    unit: str
    label: str
    query: str
    start: datetime
    end: datetime
    step_seconds: int
    series: list[Series]


class LogEntry(BaseModel):
    timestamp: datetime
    service: str
    severity: str
    message: str
    trace_id: str | None = None
    span_id: str | None = None
    request_id: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    suspicious: bool = False


class LogResult(BaseModel):
    query: str
    entries: list[LogEntry]
    truncated: bool


class TraceSummary(BaseModel):
    trace_id: str
    root_service: str
    root_name: str
    start: datetime
    duration_ms: float
    error: bool | None = None
    matched_spans: int | None = None


class TraceSearchResult(BaseModel):
    query: str
    traces: list[TraceSummary]


class Span(BaseModel):
    span_id: str
    parent_span_id: str | None
    service: str
    name: str
    kind: str
    start: datetime
    end: datetime
    duration_ms: float
    status: Literal["ok", "error", "unset"]
    status_message: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)
    depth: int = 0
    peer_service: str | None = None


class TraceDetail(BaseModel):
    trace_id: str
    spans: list[Span]
    services: list[str]
    start: datetime
    duration_ms: float
    error_spans: int
    culprit_span_id: str | None = None


class BackendStatus(BaseModel):
    backend: str
    url: str | None
    source: Literal["integration", "platform_default", "not_configured"]
    status: Literal["ok", "error", "not_configured"]
    detail: str | None = None
    latency_ms: float | None = None
