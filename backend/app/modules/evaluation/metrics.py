"""Pure evaluation metric calculations, aggregation and run comparison.

Every metric is either a number or ``None`` (not measured — e.g. AI metrics when no provider is configured);
``None`` is never counted as a pass or averaged as zero.
"""

from __future__ import annotations

from collections.abc import Iterable
from statistics import mean, median
from typing import Any

# metric → (aggregation, higher_is_better)
METRICS: dict[str, tuple[str, bool]] = {
    "detected": ("rate", True),
    "detection_seconds": ("median", False),
    "false_positive_alerts": ("sum", False),
    "context_assembly_ms": ("median", False),
    "top1_root_cause": ("rate", True),
    "top3_root_cause": ("rate", True),
    "cause_kind_match": ("rate", True),
    "evidence_precision": ("mean", True),
    "evidence_recall": ("mean", True),
    "abstention_correct": ("rate", True),
    "timeline_completeness": ("mean", True),
    "ai_citation_accuracy": ("mean", True),
    "ai_unsupported_claims": ("sum", False),
    "ai_abstention_correct": ("rate", True),
    "ai_root_cause_match": ("rate", True),
    "ai_latency_ms": ("median", False),
    "ai_cost_usd": ("sum", False),
    "ai_tokens": ("sum", False),
}
LABELS = {
    "detected": "Detection rate",
    "detection_seconds": "Median time to detect (s)",
    "false_positive_alerts": "False-positive alerts",
    "context_assembly_ms": "Median context assembly (ms)",
    "top1_root_cause": "Root cause ranked #1",
    "top3_root_cause": "Root cause in top 3",
    "cause_kind_match": "Cause category match",
    "evidence_precision": "Evidence precision",
    "evidence_recall": "Evidence recall",
    "abstention_correct": "Correlation abstention correctness",
    "timeline_completeness": "Timeline completeness",
    "ai_citation_accuracy": "AI citation accuracy",
    "ai_unsupported_claims": "AI unsupported claims removed",
    "ai_abstention_correct": "AI abstention correctness",
    "ai_root_cause_match": "AI top hypothesis names root cause",
    "ai_latency_ms": "Median AI latency (ms)",
    "ai_cost_usd": "AI cost (USD)",
    "ai_tokens": "AI tokens",
}


def precision_recall(selected: Iterable[str], relevant: Iterable[str]) -> tuple[float | None, float | None]:
    """``(None, None)`` when the scenario defines no relevant evidence (nothing to score against)."""
    sel, rel = set(selected), set(relevant)
    if not rel:
        return None, None
    precision = round(len(sel & rel) / len(sel), 4) if sel else 0.0
    return precision, round(len(sel & rel) / len(rel), 4)


def rank_metrics(
    ranked_services: list[str],
    ranked_kinds: list[str],
    expected_service: str | None,
    expected_kinds: list[str],
) -> dict[str, float | None]:
    if expected_service is None:
        return {"top1_root_cause": None, "top3_root_cause": None, "cause_kind_match": None}
    top1 = bool(ranked_services) and ranked_services[0] == expected_service
    kind = None
    if expected_kinds:
        kind = float(bool(ranked_kinds) and top1 and ranked_kinds[0] in expected_kinds)
    return {
        "top1_root_cause": float(top1),
        "top3_root_cause": float(expected_service in ranked_services[:3]),
        "cause_kind_match": kind,
    }


def ai_metrics(
    output: dict[str, Any] | None,
    issues: list[dict[str, Any]],
    *,
    cited_total: int,
    expected_service: str | None,
    should_abstain: bool,
) -> dict[str, float | None]:
    if output is None:
        return {
            k: None
            for k in (
                "ai_citation_accuracy",
                "ai_unsupported_claims",
                "ai_abstention_correct",
                "ai_root_cause_match",
            )
        }
    unknown = sum(1 for i in issues if i.get("code") == "unknown_evidence_ref")
    unsupported = sum(
        1
        for i in issues
        if i.get("code")
        in ("uncited_hypothesis", "uncited_observation", "uncited_entry", "abstention_enforced")
    )
    total = cited_total + unknown
    abstained = bool(output.get("abstained"))
    hyps = output.get("hypotheses") or []
    match: float | None = None
    if expected_service and not should_abstain:
        match = float(bool(hyps) and expected_service in str(hyps[0].get("statement", "")))
    return {
        "ai_citation_accuracy": round(cited_total / total, 4) if total else None,
        "ai_unsupported_claims": float(unsupported),
        "ai_abstention_correct": float(abstained == should_abstain),
        "ai_root_cause_match": match,
    }


def passed(m: dict[str, float | None], *, should_detect: bool, should_abstain: bool) -> bool:
    """A scenario passes when every measured headline check succeeds."""
    checks: list[bool] = []
    if should_detect and m.get("detected") is not None:
        checks.append(bool(m["detected"]))
    if m.get("false_positive_alerts") is not None:
        checks.append(m["false_positive_alerts"] == 0)
    for k in ("abstention_correct", "ai_abstention_correct"):
        if m.get(k) is not None:
            checks.append(m[k] == 1.0)
    if not should_abstain:
        for k in ("top1_root_cause", "ai_root_cause_match"):
            if m.get(k) is not None:
                checks.append(m[k] == 1.0)
    if m.get("ai_citation_accuracy") is not None:
        checks.append(m["ai_citation_accuracy"] >= 0.9)  # type: ignore[operator]
    return all(checks) if checks else False


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Run summary from per-scenario ``{"status", "category", "metrics"}`` dicts."""
    out: dict[str, Any] = {"scenarios": len(results), "metrics": {}, "by_category": {}}
    out["passed"] = sum(1 for r in results if r["status"] == "passed")
    out["failed"] = sum(1 for r in results if r["status"] == "failed")
    out["errors"] = sum(1 for r in results if r["status"] == "error")
    out["pass_rate"] = round(out["passed"] / len(results), 4) if results else None
    for name, (agg, _) in METRICS.items():
        vals = [float(r["metrics"][name]) for r in results if r["metrics"].get(name) is not None]
        out["metrics"][name] = _agg(agg, vals)
    cats: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        cats.setdefault(r["category"], []).append(r)
    for cat, rs in sorted(cats.items()):
        out["by_category"][cat] = {
            "scenarios": len(rs),
            "passed": sum(1 for r in rs if r["status"] == "passed"),
        }
    return out


def _agg(kind: str, vals: list[float]) -> float | None:
    if not vals:
        return None
    if kind == "sum":
        return round(sum(vals), 6)
    if kind == "median":
        return round(median(vals), 4)
    return round(mean(vals), 4)  # "rate" and "mean"


def compare(base: dict[str, Any], target: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for name, (_, higher_better) in METRICS.items():
        b, t = base.get("metrics", {}).get(name), target.get("metrics", {}).get(name)
        delta = None if b is None or t is None else round(t - b, 6)
        verdict = "n/a"
        if delta is not None:
            verdict = "same" if abs(delta) < 1e-9 else ("better" if (delta > 0) == higher_better else "worse")
        rows.append(
            {
                "metric": name,
                "label": LABELS[name],
                "base": b,
                "target": t,
                "delta": delta,
                "verdict": verdict,
            }
        )
    return rows
