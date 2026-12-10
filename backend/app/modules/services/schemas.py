from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

ServiceKind = Literal["application", "database", "external_api", "queue", "cache", "gateway"]
NAME_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,119}$"


class ServiceCreate(BaseModel):
    name: str = Field(pattern=NAME_PATTERN, description="Must equal the telemetry service.name")
    display_name: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=4000)
    kind: ServiceKind = "application"
    tier: int = Field(3, ge=1, le=4)
    environment: str = Field("production", max_length=64)
    team_id: uuid.UUID | None = None
    repository_url: HttpUrl | None = None
    dashboard_url: HttpUrl | None = None
    health_url: HttpUrl | None = None
    is_sandbox: bool = False
    tags: list[str] = Field(default_factory=list, max_length=20)


class ServiceUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    kind: ServiceKind | None = None
    tier: int | None = Field(default=None, ge=1, le=4)
    environment: str | None = Field(default=None, max_length=64)
    team_id: uuid.UUID | None = None
    repository_url: HttpUrl | None = None
    dashboard_url: HttpUrl | None = None
    health_url: HttpUrl | None = None
    is_sandbox: bool | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    clear_team: bool = False


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    display_name: str
    description: str
    kind: str
    tier: int
    environment: str
    team_id: uuid.UUID | None
    team_name: str | None = None
    repository_url: str | None
    dashboard_url: str | None
    health_url: str | None
    is_sandbox: bool
    discovered: bool
    tags: list[str]
    status: str
    status_reason: str | None
    status_updated_at: datetime | None
    current_version: str | None
    last_seen_at: datetime | None
    created_at: datetime
    open_incidents: int = 0
    firing_alerts: int = 0
    upstream_count: int = 0
    downstream_count: int = 0


class GoldenSignals(BaseModel):
    request_rate: float | None = None
    error_rate: float | None = None
    latency_p50: float | None = None
    latency_p95: float | None = None
    latency_p99: float | None = None
    cpu_usage: float | None = None
    memory_usage: float | None = None
    memory_utilization: float | None = None
    db_connections_saturation: float | None = None
    queue_depth: float | None = None
    up: float | None = None


class ServiceHealth(BaseModel):
    service_id: uuid.UUID
    name: str
    status: str
    reasons: list[str]
    signals: GoldenSignals
    dependencies: list[dict]
    evaluated_at: datetime
    telemetry_available: bool


class DependencyCreate(BaseModel):
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    protocol: Literal["http", "grpc", "sql", "queue", "other"] = "http"


class DependencyOut(BaseModel):
    id: uuid.UUID
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    source: str
    target: str
    protocol: str
    discovered_from: str
    is_active: bool
    first_seen_at: datetime
    last_seen_at: datetime
    call_count: int
    error_rate: float | None
    p95_ms: float | None
    health: str


class DependencyChangeOut(BaseModel):
    id: uuid.UUID
    source: str
    target: str
    change: str
    detected_at: datetime
    details: dict


class TopologyNode(BaseModel):
    id: uuid.UUID
    name: str
    display_name: str
    kind: str
    tier: int
    status: str
    team_name: str | None
    open_incidents: int
    firing_alerts: int


class Topology(BaseModel):
    nodes: list[TopologyNode]
    edges: list[DependencyOut]
    generated_at: datetime


class ImpactedService(BaseModel):
    service_id: uuid.UUID
    name: str
    tier: int
    depth: int
    path: list[str]
    status: str


class BlastRadius(BaseModel):
    service_id: uuid.UUID
    name: str
    upstream_impact: list[ImpactedService]
    downstream_suspects: list[ImpactedService]
    impact_score: float
    note: str = (
        "Estimated from observed call graphs (trace-derived and manual edges); propagation is not proven."
    )


class DiscoveryResult(BaseModel):
    traces_examined: int
    edges_seen: int
    edges_added: int
    edges_reactivated: int
    edges_deactivated: int
    services_discovered: list[str]
