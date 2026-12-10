from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl

from app.core.errors import ValidationFailed
from app.core.http import validate_outbound_url
from app.core.rbac import Role


def _safe_url(v: HttpUrl) -> HttpUrl:
    """Reject metadata/link-local targets (and hosts outside SENTINEL_OUTBOUND_ALLOWED_HOSTS) at save time."""
    try:
        validate_outbound_url(str(v))
    except ValidationFailed as exc:
        raise ValueError(exc.message) from None
    return v


SafeUrl = Annotated[HttpUrl, AfterValidator(_safe_url)]

INTEGRATION_KINDS = (
    "prometheus",
    "loki",
    "tempo",
    "alertmanager_webhook",
    "alert_webhook",
    "deployment_webhook",
    "llm",
    "sandbox_controller",
    "grafana",
)
IntegrationKind = Literal[
    "prometheus",
    "loki",
    "tempo",
    "alertmanager_webhook",
    "alert_webhook",
    "deployment_webhook",
    "llm",
    "sandbox_controller",
    "grafana",
]
INBOUND = {"alertmanager_webhook", "alert_webhook", "deployment_webhook"}


# ---- API keys ----------------------------------------------------------------------------------------
class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    role: Role = Role.ENGINEER
    expires_in_days: int | None = Field(None, ge=1, le=730)


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    role: str
    created_by: uuid.UUID | None
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str  # shown exactly once


# ---- Integrations ------------------------------------------------------------------------------------
class TelemetryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: SafeUrl
    auth_type: Literal["none", "bearer", "basic"] = "none"
    username: str | None = Field(None, max_length=200)
    tenant_header: str | None = Field(None, max_length=120)
    tenant_label: str | None = Field(None, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


class LLMIntegrationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["anthropic", "openai", "openai_compatible"]
    model: str = Field(min_length=1, max_length=120)
    base_url: SafeUrl | None = None
    max_output_tokens: int = Field(2000, ge=64, le=16000)
    timeout_seconds: float = Field(60.0, ge=5, le=300)
    price_per_1k_input: float = Field(0.003, ge=0, le=10)
    price_per_1k_output: float = Field(0.015, ge=0, le=10)


class UrlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: SafeUrl


class EmptyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


CONFIG_MODELS: dict[str, type[BaseModel]] = {
    "prometheus": TelemetryConfig,
    "loki": TelemetryConfig,
    "tempo": TelemetryConfig,
    "llm": LLMIntegrationConfig,
    "sandbox_controller": UrlConfig,
    "grafana": UrlConfig,
    "alertmanager_webhook": EmptyConfig,
    "alert_webhook": EmptyConfig,
    "deployment_webhook": EmptyConfig,
}


class IntegrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: IntegrationKind
    name: str = Field(min_length=2, max_length=120)
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    secret: str | None = Field(None, min_length=1, max_length=4000)


class IntegrationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=2, max_length=120)
    enabled: bool | None = None
    config: dict[str, Any] | None = None
    secret: str | None = Field(None, max_length=4000)  # "" clears the secret


class IntegrationOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    enabled: bool
    config: dict[str, Any]
    has_secret: bool
    has_webhook_token: bool
    webhook_url: str | None
    status: str
    last_check_at: datetime | None
    last_error: str | None
    last_received_at: datetime | None
    created_at: datetime
    updated_at: datetime


class IntegrationCreated(IntegrationOut):
    webhook_token: str | None = None  # shown exactly once


class IntegrationTestResult(BaseModel):
    ok: bool
    status: str
    latency_ms: float | None
    detail: str


class EffectiveSource(BaseModel):
    kind: str
    source: Literal["integration", "platform_default", "not_configured"]
    detail: str


# ---- Audit -------------------------------------------------------------------------------------------
class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_type: str
    actor_id: uuid.UUID | None
    actor_label: str
    action: str
    resource_type: str
    resource_id: str | None
    summary: str
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    ip_address: str | None
    user_agent: str | None
    request_id: str | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    next_cursor: str | None


# ---- Quotas / retention / flags ----------------------------------------------------------------------
class QuotaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    max_services: int
    max_members: int
    max_alert_rules: int
    max_api_keys: int
    ai_monthly_token_budget: int
    ai_monthly_cost_budget_usd: float
    ai_max_output_tokens: int
    api_rate_limit_per_minute: int
    telemetry_max_range_hours: int
    telemetry_max_log_lines: int
    telemetry_max_traces: int
    updated_at: datetime


class QuotaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_services: int | None = Field(None, ge=1, le=10000)
    max_members: int | None = Field(None, ge=1, le=10000)
    max_alert_rules: int | None = Field(None, ge=1, le=10000)
    max_api_keys: int | None = Field(None, ge=0, le=500)
    ai_monthly_token_budget: int | None = Field(None, ge=0, le=10_000_000_000)
    ai_monthly_cost_budget_usd: float | None = Field(None, ge=0, le=1_000_000)
    ai_max_output_tokens: int | None = Field(None, ge=64, le=16000)
    api_rate_limit_per_minute: int | None = Field(None, ge=10, le=100_000)
    telemetry_max_range_hours: int | None = Field(None, ge=1, le=24 * 31)
    telemetry_max_log_lines: int | None = Field(None, ge=10, le=5000)
    telemetry_max_traces: int | None = Field(None, ge=1, le=500)


class RetentionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    incidents_days: int
    evidence_snapshot_days: int
    alerts_days: int
    ai_requests_days: int
    audit_days: int
    health_snapshots_days: int
    evaluation_days: int
    updated_at: datetime
    last_purge_at: datetime | None


class RetentionUpdate(BaseModel):
    """Bounds mirror docs/operations/DATA_RETENTION.md."""

    model_config = ConfigDict(extra="forbid")

    incidents_days: int | None = Field(None, ge=30, le=3650)
    evidence_snapshot_days: int | None = Field(None, ge=7, le=3650)
    alerts_days: int | None = Field(None, ge=7, le=3650)
    ai_requests_days: int | None = Field(None, ge=30, le=3650)
    audit_days: int | None = Field(None, ge=90, le=3650)
    health_snapshots_days: int | None = Field(None, ge=1, le=90)
    evaluation_days: int | None = Field(None, ge=30, le=3650)


class FlagOut(BaseModel):
    key: str
    description: str
    default_enabled: bool
    enabled: bool
    overridden: bool


class FlagUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flags: dict[str, bool | None]  # None removes the org override


# ---- Usage / exports / overview ----------------------------------------------------------------------
class UsageOut(BaseModel):
    period_start: datetime
    ai_tokens: int
    ai_cost_usd: float
    ai_token_budget: int
    ai_cost_budget_usd: float
    ai_requests_by_status: dict[str, int]
    ai_requests_by_purpose: dict[str, int]
    ai_daily: list[dict[str, Any]]
    counts: dict[str, int]
    limits: dict[str, int]


class ExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    size_bytes: int | None
    error: str | None
    requested_by: uuid.UUID | None
    created_at: datetime
    completed_at: datetime | None
    expires_at: datetime | None


class OverviewOut(BaseModel):
    generated_at: datetime
    services: dict[str, int]
    open_incidents: list[dict[str, Any]]
    incidents_by_severity: dict[str, int]
    alerts_firing: int
    alerts_by_severity: dict[str, int]
    mtta_minutes_30d: float | None
    mttr_minutes_30d: float | None
    incidents_30d: int
    recent_deployments: list[dict[str, Any]]
    pending_actions: int
    overdue_follow_ups: int
    ai: dict[str, Any]
    integrations: list[EffectiveSource]
