"""Deterministic validation of model output (docs/ai/AI_SAFETY.md §4). Nothing the model says is trusted."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ValidationError

from app.modules.actions.catalog import CATALOG, validate_params
from app.modules.ai.pack import EvidencePack
from app.modules.ai.schemas import (
    OUTPUT_MODELS,
    HandoverOutput,
    Hypothesis,
    InvestigationOutput,
    PostmortemDraftOutput,
    TimelineOutput,
)
from app.modules.telemetry.schemas import LogQuery, MetricQuery, TraceQuery

QUERY_MODELS: dict[str, type[BaseModel]] = {"metrics": MetricQuery, "logs": LogQuery, "traces": TraceQuery}
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class ParseFailure(Exception):
    pass


def extract_json(text: str) -> dict[str, Any]:
    t = _FENCE.sub("", text.strip())
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ParseFailure("No JSON object found in the response")
    try:
        obj = json.loads(t[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ParseFailure(f"Invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise ParseFailure("Top-level JSON value must be an object")
    return obj


def parse(purpose: str, text: str) -> BaseModel:
    """Raises ParseFailure with a message suitable for a repair prompt."""
    obj = extract_json(text)
    try:
        return OUTPUT_MODELS[purpose].model_validate(obj)
    except ValidationError as exc:
        raise ParseFailure(exc.json(include_url=False)[:3000]) from exc


class Validator:
    def __init__(self, pack: EvidencePack):
        self.pack = pack
        self.issues: list[dict[str, Any]] = []

    def issue(self, code: str, detail: str, path: str | None = None) -> None:
        self.issues.append({"code": code, "detail": detail, "path": path})

    def refs(self, refs: list[str], path: str) -> list[str]:
        valid, seen = [], set()
        for r in refs:
            r = r.strip().upper().replace("EV-", "E")
            if r in self.pack.refs and r not in seen:
                valid.append(r)
                seen.add(r)
            elif r not in self.pack.refs:
                self.issue("unknown_evidence_ref", f"Reference {r!r} is not in the evidence pack", path)
        return valid

    def hypotheses(self, hyps: list[Hypothesis], path: str) -> list[Hypothesis]:
        kept = []
        for i, h in enumerate(hyps):
            p = f"{path}[{i}]"
            h.supporting_evidence = self.refs(h.supporting_evidence, p + ".supporting_evidence")
            h.contradicting_evidence = self.refs(h.contradicting_evidence, p + ".contradicting_evidence")
            if not h.supporting_evidence:
                self.issue("uncited_hypothesis", "Hypothesis dropped: no valid supporting evidence", p)
                continue
            kinds = {self.pack.kind_of(r) for r in h.supporting_evidence}
            if h.confidence == "high" and (len(h.supporting_evidence) < 2 or len(kinds) < 2):
                h.confidence = "medium"
                self.issue("confidence_capped", "High confidence needs ≥2 items of ≥2 evidence kinds", p)
            if h.confidence == "high" and h.contradicting_evidence:
                h.confidence = "medium"
                self.issue("confidence_capped", "Hypothesis with contradicting evidence cannot be high", p)
            kept.append(h)
        return kept

    def enforce_abstention(self, out: Any) -> None:
        if self.pack.sufficient:
            return
        hyps = getattr(out, "hypotheses", None) or getattr(out, "root_cause_hypotheses", None) or []
        too_confident = [h for h in hyps if h.confidence != "low"]
        if not out.abstained and too_confident:
            for h in too_confident:
                h.confidence = "low"
            out.abstained = True
            reasons = (self.pack.correlation or {}).get("sufficiency", {}).get("reasons") or [
                "No completed correlation run"
            ]
            out.abstention_reason = (
                "Evidence judged insufficient by SENTINEL: " + "; ".join(map(str, reasons))[:1500]
            )
            self.issue(
                "abstention_enforced", "Model did not abstain despite insufficient evidence; converted"
            )


def validate(
    purpose: str, parsed: BaseModel, pack: EvidencePack
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    v = Validator(pack)
    if isinstance(parsed, InvestigationOutput):
        _investigation(v, parsed)
    elif isinstance(parsed, HandoverOutput):
        parsed.observations = _observations(v, parsed.observations, "observations")
        if not pack.sufficient and not parsed.abstained and not parsed.observations:
            parsed.abstained = True
            parsed.abstention_reason = "No cited observations available"
    elif isinstance(parsed, TimelineOutput):
        kept = []
        for i, e in enumerate(parsed.entries):
            e.evidence_refs = v.refs(e.evidence_refs, f"entries[{i}].evidence_refs")
            if e.evidence_refs:
                kept.append(e)
            else:
                v.issue("uncited_entry", "Timeline entry dropped: no valid evidence", f"entries[{i}]")
        parsed.entries = sorted(kept, key=lambda e: e.at)
    elif isinstance(parsed, PostmortemDraftOutput):
        parsed.root_cause_hypotheses = v.hypotheses(parsed.root_cause_hypotheses, "root_cause_hypotheses")
        v.enforce_abstention(parsed)
    return parsed.model_dump(mode="json"), v.issues


def _observations(v: Validator, obs: list[Any], path: str) -> list[Any]:
    kept = []
    for i, o in enumerate(obs):
        o.evidence_refs = v.refs(o.evidence_refs, f"{path}[{i}].evidence_refs")
        if o.evidence_refs:
            kept.append(o)
        else:
            v.issue("uncited_observation", "Observation dropped: no valid evidence reference", f"{path}[{i}]")
    return kept


def _investigation(v: Validator, out: InvestigationOutput) -> None:
    out.observations = _observations(v, out.observations, "observations")
    out.hypotheses = v.hypotheses(out.hypotheses, "hypotheses")
    checks = []
    for i, c in enumerate(out.recommended_checks):
        p = f"recommended_checks[{i}]"
        if c.action_type not in CATALOG:
            v.issue("unknown_action", f"Action {c.action_type!r} is not in the catalogue", p)
            continue
        try:
            spec, c.params = validate_params(c.action_type, c.params)
        except ValidationError as exc:
            v.issue("invalid_action_params", exc.errors()[0].get("msg", "invalid params"), p)
            continue
        c.requires_approval = spec.requires_approval
        c.evidence_refs = v.refs(c.evidence_refs, p + ".evidence_refs")
        checks.append(c)
    out.recommended_checks = checks
    queries = []
    for i, q in enumerate(out.suggested_queries):
        try:
            model = QUERY_MODELS[q.kind]
            spec = model.model_validate(q.spec)
            q.spec = spec.model_dump(mode="json", exclude_none=True)
            queries.append(q)
        except ValidationError as exc:
            v.issue("invalid_query", exc.errors()[0].get("msg", "invalid query"), f"suggested_queries[{i}]")
    out.suggested_queries = queries
    v.enforce_abstention(out)
    if not out.abstained and not out.observations and not out.hypotheses and v.pack.items:
        out.abstained = True
        out.abstention_reason = "No statement in the response could be tied to evidence"
        v.issue("abstention_enforced", "Every statement was uncited; converted to abstention")
