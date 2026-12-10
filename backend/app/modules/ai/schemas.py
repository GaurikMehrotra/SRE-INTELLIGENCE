"""AI contracts. Model output must parse into these (``extra="forbid"``) before validation rules run."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Confidence = Literal["low", "medium", "high"]
Category = Literal[
    "dependency_failure",
    "deployment",
    "resource_saturation",
    "database",
    "network",
    "code_error",
    "configuration",
    "unknown",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Observation(_Strict):
    statement: str = Field(min_length=3, max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)


class Hypothesis(_Strict):
    statement: str = Field(min_length=3, max_length=1000)
    confidence: Confidence = "low"
    supporting_evidence: list[str] = Field(default_factory=list, max_length=20)
    contradicting_evidence: list[str] = Field(default_factory=list, max_length=20)
    reasoning: str = Field("", max_length=2000)
    category: Category = "unknown"


class RecommendedCheck(_Strict):
    title: str = Field(min_length=3, max_length=300)
    rationale: str = Field("", max_length=1000)
    action_type: str = Field(max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)
    requires_approval: bool = False


class SuggestedQuery(_Strict):
    kind: Literal["metrics", "logs", "traces"]
    spec: dict[str, Any]
    purpose: str = Field("", max_length=500)


class InvestigationOutput(_Strict):
    summary: str = Field("", max_length=3000)
    observations: list[Observation] = Field(default_factory=list, max_length=30)
    hypotheses: list[Hypothesis] = Field(default_factory=list, max_length=10)
    recommended_checks: list[RecommendedCheck] = Field(default_factory=list, max_length=10)
    suggested_queries: list[SuggestedQuery] = Field(default_factory=list, max_length=10)
    missing_information: list[str] = Field(default_factory=list, max_length=20)
    uncertainty: str = Field("", max_length=2000)
    abstained: bool = False
    abstention_reason: str | None = Field(None, max_length=2000)


class HandoverOutput(_Strict):
    situation: str = Field(max_length=3000)
    observations: list[Observation] = Field(default_factory=list, max_length=20)
    actions_taken: list[str] = Field(default_factory=list, max_length=20)
    open_questions: list[str] = Field(default_factory=list, max_length=20)
    next_steps: list[str] = Field(default_factory=list, max_length=20)
    abstained: bool = False
    abstention_reason: str | None = None


class TimelineEntry(_Strict):
    at: datetime
    description: str = Field(max_length=500)
    evidence_refs: list[str] = Field(default_factory=list, max_length=10)


class TimelineOutput(_Strict):
    entries: list[TimelineEntry] = Field(default_factory=list, max_length=60)
    narrative: str = Field("", max_length=3000)
    abstained: bool = False
    abstention_reason: str | None = None


class PostmortemDraftOutput(_Strict):
    summary: str = Field(max_length=4000)
    impact: str = Field("", max_length=4000)
    root_cause_hypotheses: list[Hypothesis] = Field(default_factory=list, max_length=5)
    contributing_factors: list[str] = Field(default_factory=list, max_length=20)
    lessons_learned: list[str] = Field(default_factory=list, max_length=20)
    detection_gaps: list[str] = Field(default_factory=list, max_length=20)
    follow_ups: list[str] = Field(default_factory=list, max_length=20)
    abstained: bool = False
    abstention_reason: str | None = None


OUTPUT_MODELS: dict[str, type[_Strict]] = {
    "summary": InvestigationOutput,
    "hypotheses": InvestigationOutput,
    "diagnostics": InvestigationOutput,
    "gaps": InvestigationOutput,
    "chat": InvestigationOutput,
    "handover": HandoverOutput,
    "timeline": TimelineOutput,
    "postmortem": PostmortemDraftOutput,
}
Purpose = Literal["summary", "hypotheses", "diagnostics", "handover", "timeline", "gaps", "chat"]


class AnalysisRequest(BaseModel):
    purpose: Purpose
    question: str = Field("", max_length=2000)


class ValidationIssue(BaseModel):
    code: str
    detail: str
    path: str | None = None


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    incident_id: uuid.UUID
    correlation_run_id: uuid.UUID | None
    purpose: str
    question: str
    status: str
    output: dict[str, Any]
    evidence_refs: list[str]
    abstained: bool
    provider: str
    model: str
    error: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    completed_at: datetime | None
    feedback: str | None
    feedback_comment: str | None
    validation_issues: list[dict[str, Any]] = Field(default_factory=list)


class FeedbackIn(BaseModel):
    rating: Literal["helpful", "not_helpful"]
    comment: str = Field("", max_length=2000)


class AIStatus(BaseModel):
    enabled: bool
    provider: str
    model: str
    source: str
    month_tokens_used: int
    month_tokens_budget: int
    month_cost_usd: float
    month_cost_budget_usd: float
