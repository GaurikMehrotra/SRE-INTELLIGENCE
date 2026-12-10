"""The closed catalogue of actions SENTINEL can run. There is no free-form command or shell execution.

- ``diagnostic`` actions are read-only structured queries; users with ``actions:run_diagnostic`` run them.
- ``remediation`` actions always require approval by a second person (four-eyes) and execute only against
  sandbox services through the sandbox controller. For non-sandbox services they run in ``simulate`` mode, which
  returns the plan without touching anything.
"""

from __future__ import annotations

import builtins
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NAME = r"^[a-z0-9][a-z0-9._-]{0,119}$"


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceParam(_P):
    service: str = Field(pattern=NAME)


class MetricsParams(ServiceParam):
    signal: str = "error_rate"
    minutes: int = Field(60, ge=5, le=360)


class LogsParams(ServiceParam):
    severities: list[Literal["WARN", "ERROR", "FATAL"]] = Field(
        default_factory=lambda: ["ERROR", "FATAL"]  # type: ignore[arg-type,return-value]
    )
    text: str | None = Field(None, max_length=200)
    minutes: int = Field(30, ge=5, le=360)


class TracesParams(ServiceParam):
    status: Literal["any", "error", "ok"] = "error"
    min_duration_ms: int | None = Field(None, ge=0, le=600_000)
    minutes: int = Field(30, ge=5, le=360)


class DeploymentsParams(_P):
    service: str | None = Field(None, pattern=NAME)
    hours: int = Field(6, ge=1, le=72)


class ScaleParams(ServiceParam):
    replicas: int = Field(ge=1, le=20)


class FeatureFlagParams(ServiceParam):
    flag: str = Field(pattern=r"^[a-z0-9_.-]{1,64}$")
    enabled: bool


class ClearFaultParams(ServiceParam):
    fault_type: str | None = Field(None, max_length=64, pattern=r"^[a-z_]+$")


@dataclass(frozen=True)
class ActionSpec:
    type: str
    category: Literal["diagnostic", "remediation"]
    label: str
    description: str
    params: builtins.type[BaseModel]
    risk_level: Literal["none", "low", "medium", "high"]
    sandbox_endpoint: str | None = None

    @property
    def requires_approval(self) -> bool:
        return self.category == "remediation"

    def as_dict(self) -> dict[str, object]:
        return {
            "type": self.type,
            "category": self.category,
            "label": self.label,
            "description": self.description,
            "risk_level": self.risk_level,
            "requires_approval": self.requires_approval,
            "params_schema": self.params.model_json_schema(),
        }


CATALOG: dict[str, ActionSpec] = {
    a.type: a
    for a in [
        ActionSpec(
            "query_metrics",
            "diagnostic",
            "Query metrics",
            "Range query of a catalogue signal for one service.",
            MetricsParams,
            "none",
        ),
        ActionSpec(
            "query_logs",
            "diagnostic",
            "Search logs",
            "Recent logs for a service, by severity/text.",
            LogsParams,
            "none",
        ),
        ActionSpec(
            "search_traces",
            "diagnostic",
            "Search traces",
            "Recent traces for a service.",
            TracesParams,
            "none",
        ),
        ActionSpec(
            "check_service_health",
            "diagnostic",
            "Check service health",
            "Golden signals and deterministic health classification.",
            ServiceParam,
            "none",
        ),
        ActionSpec(
            "check_dependencies",
            "diagnostic",
            "Check dependencies",
            "Health and error rate of the service's dependency edges.",
            ServiceParam,
            "none",
        ),
        ActionSpec(
            "recent_deployments",
            "diagnostic",
            "Recent deployments",
            "Deployments in the last N hours.",
            DeploymentsParams,
            "none",
        ),
        ActionSpec(
            "blast_radius",
            "diagnostic",
            "Blast radius",
            "Upstream impact and downstream suspects.",
            ServiceParam,
            "none",
        ),
        ActionSpec(
            "restart_service",
            "remediation",
            "Restart service",
            "Restart the service's process (sandbox controller).",
            ServiceParam,
            "medium",
            "/sandbox/restart",
        ),
        ActionSpec(
            "rollback_deployment",
            "remediation",
            "Roll back deployment",
            "Revert the service to its previous release.",
            ServiceParam,
            "high",
            "/sandbox/rollback",
        ),
        ActionSpec(
            "scale_service",
            "remediation",
            "Scale service",
            "Change the replica count (simulation only: the demo sandbox runs single replicas).",
            ScaleParams,
            "medium",
        ),
        ActionSpec(
            "toggle_feature_flag",
            "remediation",
            "Toggle feature flag",
            "Turn an application feature flag on or off (simulation only).",
            FeatureFlagParams,
            "medium",
        ),
        ActionSpec(
            "clear_fault",
            "remediation",
            "Clear injected fault",
            "Remove chaos faults from a sandbox service.",
            ClearFaultParams,
            "low",
            "/sandbox/clear-fault",
        ),
    ]
}


def validate_params(action_type: str, params: dict[str, object]) -> tuple[ActionSpec, dict[str, object]]:
    spec = CATALOG.get(action_type)
    if spec is None:
        raise KeyError(action_type)
    return spec, spec.params.model_validate(params).model_dump(exclude_none=True)
