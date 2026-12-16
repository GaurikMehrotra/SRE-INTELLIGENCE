"""Pure, deterministic analysis used by the correlation engine (no I/O; unit-testable).

- ``detect_anomaly``: baseline vs incident window for one metric series.
- ``rank_candidates``: combine evidence into scored candidate causes with explicit rationale.
- ``assess_sufficiency``: decide whether the evidence supports a conclusion (drives AI abstention).
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

# Minimum absolute deviation per unit before anything counts as anomalous (avoids flagging noise on flat lines).
ABS_FLOOR = {
    "ratio": 0.02,
    "seconds": 0.05,
    "rps": 0.5,
    "cores": 0.1,
    "bytes": 16 * 1024 * 1024,
    "count": 3.0,
}
Z_THRESHOLD = 3.0
REL_THRESHOLD = 0.5


@dataclass
class Anomaly:
    service: str
    signal: str
    unit: str
    target: str | None
    baseline_mean: float | None
    baseline_std: float | None
    peak: float
    last: float | None
    onset: datetime | None
    zscore: float
    relative_change: float | None
    direction: str  # "up" | "down"
    anomalous: bool
    points: list[tuple[float, float | None]]


def _clean(points: list[tuple[float, float | None]]) -> list[tuple[float, float]]:
    return [(t, v) for t, v in points if v is not None and not math.isnan(v) and not math.isinf(v)]


def detect_anomaly(
    service: str,
    signal: str,
    unit: str,
    points: list[tuple[float, float | None]],
    split: datetime,
    *,
    higher_is_worse: bool = True,
    target: str | None = None,
) -> Anomaly | None:
    """Compare the incident portion (t ≥ split) against the baseline (t < split)."""
    pts = _clean(points)
    if not pts:
        return None
    s = split.timestamp()
    base = [v for t, v in pts if t < s]
    inc = [(t, v) for t, v in pts if t >= s]
    if not inc:
        return None
    floor = ABS_FLOOR.get(unit, 0.0)
    mean = statistics.fmean(base) if base else None
    std = statistics.pstdev(base) if len(base) >= 2 else 0.0
    # Judge on the *sustained* extreme (exceeded by ≥3 points) so a single noisy sample is not an anomaly.
    ordered = sorted((v for _, v in inc), reverse=higher_is_worse)
    sustained = ordered[min(2, len(ordered) - 1)] if len(ordered) >= 6 else ordered[0]
    if higher_is_worse:
        peak_t, peak = max(inc, key=lambda p: p[1])
        delta = sustained - (mean if mean is not None else 0.0)
    else:
        peak_t, peak = min(inc, key=lambda p: p[1])
        delta = (mean if mean is not None else sustained) - sustained
    scale = max(std or 0.0, floor, abs(mean or 0.0) * 0.05, 1e-9)
    z = delta / scale
    rel = (delta / abs(mean)) if mean is not None and mean != 0.0 else None
    if mean is None:
        # No baseline: only absolute evidence (e.g. error ratio jumping from nothing) can count.
        anomalous = delta >= floor * 5 if higher_is_worse else False
    else:
        anomalous = delta >= floor and (z >= Z_THRESHOLD or (rel is not None and rel >= REL_THRESHOLD))
    onset = None
    if anomalous:
        thr = delta * 0.3  # first point that has moved ≥30% of the way to the peak deviation
        for t, v in inc:
            dev = (v - (mean or 0.0)) if higher_is_worse else ((mean or v) - v)
            if dev >= max(thr, floor):
                onset = datetime.fromtimestamp(t, tz=split.tzinfo)
                break
        onset = onset or datetime.fromtimestamp(peak_t, tz=split.tzinfo)
    return Anomaly(
        service=service,
        signal=signal,
        unit=unit,
        target=target,
        baseline_mean=mean,
        baseline_std=std if base else None,
        peak=peak,
        last=inc[-1][1],
        onset=onset,
        zscore=round(min(z, 99.0), 2),
        relative_change=round(rel, 3) if rel is not None else None,
        direction="up" if higher_is_worse else "down",
        anomalous=anomalous,
        points=downsample(points, 60),
    )


def downsample(points: list[tuple[float, float | None]], n: int) -> list[tuple[float, float | None]]:
    if len(points) <= n:
        return points
    step = len(points) / n
    return [points[int(i * step)] for i in range(n)]


_NUM = re.compile(r"\b[0-9a-f]{8,}\b|\b\d+(\.\d+)?\b", re.IGNORECASE)


def log_signature(message: str) -> str:
    """Normalise a log line into a grouping signature (numbers/ids stripped)."""
    msg = message.strip().splitlines()[0] if message.strip() else ""
    try:  # JSON logs from the demo services: use the message field
        import json

        obj = json.loads(msg)
        if isinstance(obj, dict):
            msg = str(obj.get("message") or obj.get("msg") or msg)
    except (ValueError, TypeError):
        pass
    return _NUM.sub("#", msg)[:200]


@dataclass
class EvidenceItem:
    ref: str
    kind: str
    service: str | None
    title: str
    occurred_at: datetime | None
    score: float
    is_anomalous: bool
    data: dict[str, object] = field(default_factory=dict)


@dataclass
class Candidate:
    service: str
    kind: str  # deployment | dependency | resource | errors | latency | external
    score: float
    rationale: list[str]
    supporting_refs: list[str]
    contradicting_refs: list[str]


RESOURCE_SIGNALS = {"cpu_usage", "memory_utilization", "db_connections_saturation", "queue_depth"}


def _restores_earlier_version(
    newest_first: list[EvidenceItem], onset: datetime | None
) -> EvidenceItem | None:
    """The latest deploy before onset, if it put back code that was already running: a rollback to the
    version in place before the change window, or a re-deploy of the same version. Such a deploy adds
    nothing new, so neither it nor the change it undid can explain a fault that starts afterwards.
    Unknown versions return None, which keeps the usual deployment bonus."""
    if onset is None:
        return None
    window = [
        d for d in newest_first if d.occurred_at and 0 <= (onset - d.occurred_at).total_seconds() <= 1800
    ]
    if not window:
        return None
    latest, oldest = window[0], window[-1]
    version = latest.data.get("version")
    if not version:
        return None
    if version == latest.data.get("previous_version"):
        return latest
    if len(window) > 1 and version == oldest.data.get("previous_version"):
        return latest
    return None


def rank_candidates(
    evidence: list[EvidenceItem],
    *,
    downstream: dict[str, set[str]],
    onset: datetime | None,
    external: set[str],
) -> tuple[list[Candidate], list[dict[str, object]]]:
    """Score each anomalous service as a potential origin. ``downstream[s]`` = services s calls."""
    by_service: dict[str, list[EvidenceItem]] = defaultdict(list)
    for e in evidence:
        if e.service:
            by_service[e.service].append(e)
    anomalous = {s for s, items in by_service.items() if any(i.is_anomalous for i in items)}
    failing_targets: dict[str, set[str]] = defaultdict(set)  # target → callers reporting failed calls
    for e in evidence:
        tgt = e.data.get("target")
        if e.kind == "metric" and e.is_anomalous and tgt and e.service:
            failing_targets[str(tgt)].add(e.service)
    unhealthy = anomalous | set(failing_targets)
    onsets = {
        s: min(
            (i.occurred_at for i in items if i.is_anomalous and i.kind == "metric" and i.occurred_at),
            default=None,
        )
        for s, items in by_service.items()
    }
    ordered = sorted((t, s) for s, t in onsets.items() if t)
    rank_of = {s: idx for idx, (_, s) in enumerate(ordered)}
    contradictions: list[dict[str, object]] = []
    cands: list[Candidate] = []
    trace_culprits = Counter(
        str(e.data.get("culprit_service"))
        for e in evidence
        if e.kind == "trace" and e.data.get("culprit_service")
    )
    total_traces = sum(trace_culprits.values())

    for svc in sorted(
        anomalous
        | {t for t in failing_targets if t in external}
        | {s for s in by_service if any(i.kind == "deployment" for i in by_service[s])}
    ):
        items = by_service[svc]
        rationale: list[str] = []
        support: list[str] = []
        contra: list[str] = []
        score = 0.0
        metrics = [i for i in items if i.kind == "metric" and i.is_anomalous]
        if metrics:
            strongest = max(metrics, key=lambda i: i.score)
            score += 0.35 * min(strongest.score, 1.0)
            support += [m.ref for m in sorted(metrics, key=lambda i: -i.score)[:4]]
            rationale.append(
                f"{len(metrics)} anomalous metric(s), strongest [{strongest.ref}] {strongest.title}"
            )
        if svc in rank_of and len(ordered) > 1:
            earliness = 1.0 - rank_of[svc] / (len(ordered) - 1)
            score += 0.2 * earliness
            if rank_of[svc] == 0:
                rationale.append("earliest anomaly onset among affected services")
        elif svc in rank_of:
            score += 0.2
        deps = downstream.get(svc, set())
        unhealthy_deps = deps & unhealthy
        if metrics and deps and not unhealthy_deps:
            score += 0.2
            rationale.append("all of its dependencies look healthy → likely origin rather than victim")
        elif unhealthy_deps:
            rationale.append(f"its dependencies are also anomalous: {', '.join(sorted(unhealthy_deps))}")
            score -= 0.1
        kind = "errors"
        if any(m.data.get("signal") in RESOURCE_SIGNALS for m in metrics):
            kind = "resource"
        elif metrics and all(str(m.data.get("signal", "")).startswith("latency") for m in metrics):
            kind = "latency"
        if svc in external:
            kind = "external"
        deploys = [i for i in items if i.kind == "deployment"]
        deploy_refs = {d.ref for d in deploys}
        suspect_deploy = False
        newest_first = sorted(
            deploys, key=lambda i: i.occurred_at.timestamp() if i.occurred_at else 0.0, reverse=True
        )
        restored = _restores_earlier_version(newest_first, onset)
        if restored:
            rationale.append(
                f"latest deployment [{restored.ref}] {restored.title} restored a version that was already "
                "running, so recent deploys are not counted as a cause"
            )
        for d in newest_first:
            if onset and d.occurred_at:
                lead = (onset - d.occurred_at).total_seconds()
                if 0 <= lead <= 1800 and restored:
                    continue
                if 0 <= lead <= 1800:
                    # One bonus per service: a deploy, its rollback and a re-deploy are one change window,
                    # not three independent pieces of evidence.
                    if not suspect_deploy:
                        score += 0.25
                        kind = "deployment"
                        suspect_deploy = True
                    support.append(d.ref)
                    rationale.append(f"deployment [{d.ref}] {d.title} {int(lead // 60)} min before onset")
                elif lead < 0:
                    contra.append(d.ref)
                    contradictions.append(
                        {
                            "refs": [d.ref],
                            "service": svc,
                            "kind": "deployment_after_onset",
                            "detail": f"Deployment [{d.ref}] happened after the anomaly onset, so it cannot have caused it",
                        }
                    )
        dep_errs = [
            i for i in evidence if i.kind == "metric" and i.is_anomalous and i.data.get("target") == svc
        ]
        if dep_errs:
            callers = failing_targets.get(svc, set())
            # several independent callers failing against the same dependency is strong origin evidence
            score += 0.1 if len(callers) < 2 else 0.35
            if not metrics and svc in external:
                score += 0.2  # external: we can only ever observe it through its callers
            kind = "external" if svc in external else ("dependency" if kind == "errors" else kind)
            support += [i.ref for i in dep_errs[:3]]
            rationale.append(f"callers report failing calls to {svc}")
        if total_traces and trace_culprits.get(svc):
            share = trace_culprits[svc] / total_traces
            score += 0.15 * share
            support += [
                e.ref for e in evidence if e.kind == "trace" and e.data.get("culprit_service") == svc
            ][:3]
            rationale.append(f"culprit span in {trace_culprits[svc]}/{total_traces} sampled error traces")
        logs = [i for i in items if i.kind == "log"]
        if logs:
            score += 0.05
            support += [i.ref for i in logs[:2]]
        if deploys and not [r for r in support if r not in deploy_refs]:
            continue  # a deploy without any symptom of its own is context, not a candidate
        if score <= 0.05:
            continue
        cands.append(
            Candidate(svc, kind, round(min(score, 1.0), 3), rationale, list(dict.fromkeys(support)), contra)
        )

    # Equal scores: the service deeper in the call graph first. A callee's failure explains its callers'
    # symptoms, not the other way round; the name only breaks ties between unrelated services.
    depth = _call_depths(downstream)
    cands.sort(key=lambda c: (-c.score, depth.get(c.service, 0), c.service))
    if len(cands) >= 2:
        top, second = cands[0], cands[1]
        related = _reaches(downstream, top.service, second.service) or _reaches(
            downstream, second.service, top.service
        )
        if not related and second.score >= 0.35 and second.score >= 0.5 * top.score:
            contradictions.append(
                {
                    "refs": second.supporting_refs[:3],
                    "service": top.service,
                    "kind": "independent_origins",
                    "detail": f"{second.service} also looks like an origin and is not connected to "
                    f"{top.service} in the dependency graph: possibly two independent failures",
                }
            )
    if cands and total_traces:
        top_trace = trace_culprits.most_common(1)[0][0]
        if top_trace != cands[0].service and trace_culprits[top_trace] / total_traces >= 0.6:
            contradictions.append(
                {
                    "refs": [
                        e.ref
                        for e in evidence
                        if e.kind == "trace" and e.data.get("culprit_service") == top_trace
                    ][:3],
                    "service": top_trace,
                    "detail": f"Most sampled error traces blame {top_trace}, but metrics rank {cands[0].service} first",
                }
            )
    return cands, contradictions


def _refs(c: dict[str, object]) -> list[str]:
    refs = c.get("refs")
    return [str(r) for r in refs] if isinstance(refs, list) else []


def _call_depths(downstream: dict[str, set[str]]) -> dict[str, int]:
    """Longest call chain below each service (0 = calls nothing); cycles are cut where they close."""
    memo: dict[str, int] = {}

    def visit(node: str, path: frozenset[str]) -> int:
        if node not in memo:
            below = [
                visit(c, path | {node}) + 1 for c in downstream.get(node, ()) if c not in path and c != node
            ]
            memo[node] = max(below, default=0)
        return memo[node]

    for n in list(downstream):
        visit(n, frozenset())
    return memo


def _reaches(downstream: dict[str, set[str]], src: str, dst: str) -> bool:
    seen, stack = set(), [src]
    while stack:
        cur = stack.pop()
        for nxt in downstream.get(cur, set()):
            if nxt == dst:
                return True
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return False


@dataclass
class Sufficiency:
    sufficient: bool
    confidence: str  # high | medium | low | none
    reasons: list[str]
    evidence_kinds: list[str]

    def as_dict(self) -> dict[str, object]:
        return {
            "sufficient": self.sufficient,
            "confidence": self.confidence,
            "reasons": self.reasons,
            "evidence_kinds": self.evidence_kinds,
        }


def assess_sufficiency(
    evidence: list[EvidenceItem],
    candidates: list[Candidate],
    gaps: list[dict[str, object]],
    contradictions: list[dict[str, object]],
) -> Sufficiency:
    kinds = sorted({e.kind for e in evidence if e.is_anomalous or e.kind in ("deployment", "trace", "log")})
    reasons: list[str] = []
    if not evidence:
        return Sufficiency(False, "none", ["No evidence could be collected"], [])
    if not candidates:
        reasons.append("No service shows anomalous telemetry in the incident window")
        return Sufficiency(False, "none", reasons + [str(g.get("detail")) for g in gaps][:3], kinds)
    top = candidates[0]
    margin = top.score - (candidates[1].score if len(candidates) > 1 else 0.0)
    independent = {e.kind for e in evidence if e.ref in top.supporting_refs}
    if len(independent) < 2:
        reasons.append(f"Top candidate {top.service} is supported by only one kind of evidence")
    if top.score < 0.4:
        reasons.append(f"Top candidate score {top.score:.2f} is below 0.40")
    if margin < 0.1:
        reasons.append(f"Top two candidates are within {margin:.2f} of each other")
    blocking = [
        c
        for c in contradictions
        if c.get("kind") != "deployment_after_onset"  # rules out the deploy, not the service
        and (top.service == c.get("service") or set(_refs(c)) & set(top.supporting_refs))
    ]
    if blocking:
        reasons.append("Evidence for the top candidate is contradicted")
    if any(g.get("kind") == "backend_unavailable" for g in gaps):
        reasons.append("At least one telemetry backend was unavailable")
    if not reasons:
        conf = "high" if top.score >= 0.65 and margin >= 0.2 else "medium"
        return Sufficiency(
            True, conf, [f"{top.service} ranks first with {len(top.supporting_refs)} supporting items"], kinds
        )
    sufficient = len(reasons) == 1 and reasons[0].startswith("Top two") and top.score >= 0.5
    return Sufficiency(sufficient, "low" if sufficient or top.score >= 0.3 else "none", reasons, kinds)


def window_for(
    started_at: datetime, ended_at: datetime, *, before: timedelta, max_span: timedelta
) -> tuple[datetime, datetime]:
    start = started_at - before
    if ended_at - start > max_span:
        start = ended_at - max_span
    return start, ended_at
