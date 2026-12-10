"""Replay mode: run the real detection state machine, correlation ranking and (optionally) the AI pipeline
over a scenario's deterministic, seeded telemetry. No database, network or stack is needed for the
deterministic stages, so results are exactly reproducible across runs and machines."""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from app.core.redaction import injection_scan, redact_text
from app.modules.ai.pack import EvidencePack, PackItem, _excerpt
from app.modules.alerts.engine import step
from app.modules.alerts.rules import DEFAULT_RULES
from app.modules.correlation import analysis
from app.modules.evaluation import metrics
from app.modules.evaluation.dataset import Scenario, SeriesSpec
from app.modules.telemetry import catalog

T0 = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)  # fixed fault start → reproducible timestamps
RESOLVE_AFTER, NO_DATA_AFTER = 3, 5


@dataclass
class Fired:
    rule: str
    signal: str
    service: str
    severity: str
    at: datetime
    value: float


@dataclass
class ReplayResult:
    metrics: dict[str, float | None]
    details: dict[str, Any]
    pack: EvidencePack | None = None
    key_of_ref: dict[str, str] = field(default_factory=dict)


def series_points(
    spec: SeriesSpec, seed: int, pre_min: int, post_min: int, step_s: int
) -> list[tuple[float, float | None]]:
    rng = random.Random(f"{seed}:{spec.service}:{spec.signal}:{spec.target}")
    unit = catalog.SIGNALS[spec.signal].unit
    pts: list[tuple[float, float | None]] = []
    for off in range(-pre_min * 60, post_min * 60 + 1, step_s):
        t = (T0 + timedelta(seconds=off)).timestamp()
        if spec.drop_after_s is not None and off >= spec.drop_after_s:
            pts.append((t, None))
            continue
        level = spec.baseline
        if spec.fault is not None and off >= spec.onset_offset_s:
            if spec.recover_offset_s is None or off < spec.recover_offset_s:
                frac = min(1.0, (off - spec.onset_offset_s + step_s) / max(spec.ramp_seconds, step_s))
                level = spec.baseline + (spec.fault - spec.baseline) * frac
        v = level + rng.gauss(0, spec.noise)
        v = max(0.0, v)
        if unit == "ratio":
            v = min(1.0, v)
        pts.append((t, round(v, 6)))
    return pts


def detect(
    scenario: Scenario, series: dict[tuple[str, str, str | None], list[tuple[float, float | None]]]
) -> list[Fired]:
    """Feed each (rule, service) pair through the production ``step`` state machine."""
    per_service: dict[tuple[str, str], dict[float, float | None]] = {}
    for (svc, sig, _target), pts in series.items():
        worst = per_service.setdefault((svc, sig), {})
        hib = catalog.SIGNALS[sig].higher_is_worse
        for t, v in pts:
            prev = worst.get(t)
            if v is None:
                worst.setdefault(t, None)
            elif prev is None or (v > prev if hib else v < prev):
                worst[t] = v
    fired: list[Fired] = []
    for r in DEFAULT_RULES:
        rule = SimpleNamespace(alert_on_no_data=False, **r)
        for (svc, sig), vals in sorted(per_service.items()):
            if sig != r["signal"]:
                continue
            st = SimpleNamespace(
                state="ok",
                no_data_count=0,
                clear_count=0,
                pending_since=None,
                firing_since=None,
                last_value=None,
                last_evaluated_at=None,
            )
            for ts in sorted(vals):
                tr = step(
                    st,  # type: ignore[arg-type]
                    vals[ts],
                    rule,  # type: ignore[arg-type]
                    datetime.fromtimestamp(ts, UTC),
                    resolve_after=RESOLVE_AFTER,
                    no_data_after=NO_DATA_AFTER,
                )
                if tr.fire:
                    fired.append(
                        Fired(
                            r["name"],
                            sig,
                            svc,
                            r["severity"],
                            datetime.fromtimestamp(ts, UTC),
                            float(vals[ts] or 0),
                        )
                    )
    return sorted(fired, key=lambda f: (f.at, f.service, f.rule))


def run(scenario: Scenario) -> ReplayResult:
    rp, exp = scenario.replay, scenario.expected
    t_start = time.perf_counter()
    series = {
        (s.service, s.signal, s.target): series_points(
            s, rp.seed, rp.pre_minutes, rp.post_minutes, rp.step_seconds
        )
        for s in rp.series
    }
    fired = detect(scenario, series)
    affected = set(exp.affected_services)
    true_fires = [f for f in fired if f.service in affected and f.at >= T0]
    false_fires = [f for f in fired if f.service not in affected or f.at < T0]
    first = true_fires[0] if true_fires else None
    det_s = (first.at - T0).total_seconds() if first else None
    detected = det_s is not None and det_s <= exp.max_detection_seconds

    # ---- correlation (same ranking/sufficiency code the engine uses) ----
    t_ctx = time.perf_counter()
    started = first.at if first else T0 + timedelta(minutes=1)
    split = started - timedelta(minutes=2)
    items: list[analysis.EvidenceItem] = []
    key_of_ref: dict[str, str] = {}

    def add(key: str, item: analysis.EvidenceItem) -> None:
        key_of_ref[item.ref] = key
        items.append(item)

    for f in fired[:10]:
        ref = f"E{len(items) + 1}"
        add(
            f"alert:{f.service}:{f.signal}",
            analysis.EvidenceItem(
                ref,
                "alert",
                f.service,
                f"Alert: {f.rule} on {f.service}",
                f.at,
                0.4,
                True,
                {"severity": f.severity, "signal": f.signal, "value": round(f.value, 4), "status": "firing"},
            ),
        )
    anomalies: list[analysis.Anomaly] = []
    gaps: list[dict[str, object]] = [g.model_dump() for g in rp.gaps]
    for (svc, sig, target), pts in sorted(
        series.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or "")
    ):
        spec = catalog.SIGNALS[sig]
        a = analysis.detect_anomaly(
            svc, sig, spec.unit, pts, split, higher_is_worse=spec.higher_is_worse, target=target
        )
        if a is None:
            gaps.append(
                {
                    "kind": "no_metrics",
                    "detail": f"No {sig} data for {svc} in the incident window",
                    "service": svc,
                }
            )
            continue
        if all(v is None for t, v in pts if t >= split.timestamp()):
            gaps.append(
                {"kind": "telemetry_drop", "detail": f"{svc} stopped reporting {sig}", "service": svc}
            )
        if not a.anomalous:
            continue
        anomalies.append(a)
        key = f"metric:{svc}:{sig}" + (f":{target}" if target else "")
        tgt = f" → {target}" if target else ""
        add(
            key,
            analysis.EvidenceItem(
                f"E{len(items) + 1}",
                "metric",
                svc,
                f"{svc}{tgt} {spec.label.lower()} {'rose' if a.direction == 'up' else 'dropped'} to {a.peak:.4g}",
                a.onset,
                min(1.0, a.zscore / 10),
                True,
                {
                    "signal": sig,
                    "unit": spec.unit,
                    "target": target,
                    "baseline_mean": a.baseline_mean,
                    "peak": a.peak,
                    "last": a.last,
                    "zscore": a.zscore,
                    "relative_change": a.relative_change,
                },
            ),
        )
    for ev in rp.events:
        add(
            ev.key,
            analysis.EvidenceItem(
                f"E{len(items) + 1}",
                ev.kind,
                ev.service,
                ev.title,
                T0 + timedelta(seconds=ev.offset_s),
                ev.score,
                ev.anomalous,
                dict(ev.data),
            ),
        )
    onsets = [a.onset for a in anomalies if a.onset]
    onset = min(onsets) if onsets else None
    downstream = {k: set(v) for k, v in rp.topology.items()}
    cands, contradictions = analysis.rank_candidates(
        items, downstream=downstream, onset=onset, external=set(rp.external)
    )
    suff = analysis.assess_sufficiency(items, cands, gaps, contradictions)
    ctx_ms = (time.perf_counter() - t_ctx) * 1000

    selected = {
        key_of_ref[r]
        for r in (cands[0].supporting_refs if cands and suff.sufficient else [])
        if r in key_of_ref
    }
    prec, rec = metrics.precision_recall(selected, exp.relevant)
    m: dict[str, float | None] = {
        "detected": float(detected) if exp.should_detect else None,  # benign scenarios: see false positives
        "detection_seconds": det_s,
        "false_positive_alerts": float(len(false_fires)),
        "context_assembly_ms": round(ctx_ms, 3),
        "evidence_precision": prec,
        "evidence_recall": rec,
        "abstention_correct": float((not suff.sufficient) == exp.should_abstain),
        "timeline_completeness": None,  # only measurable on a real incident (live mode)
        **metrics.rank_metrics(
            [c.service for c in cands], [c.kind for c in cands], exp.root_cause_service, exp.root_cause_kinds
        ),
    }
    correlation = {
        "onset_at": onset.isoformat() if onset else None,
        "services_considered": sorted(rp.topology),
        "candidate_causes": [
            {
                "service": c.service,
                "kind": c.kind,
                "score": c.score,
                "rationale": c.rationale,
                "supporting_refs": c.supporting_refs,
                "contradicting_refs": c.contradicting_refs,
            }
            for c in cands[:5]
        ],
        "gaps": [g.get("detail") for g in gaps][:15],
        "contradictions": [{"detail": c.get("detail"), "refs": c.get("refs")} for c in contradictions][:10],
        "sufficiency": suff.as_dict(),
    }
    pack = EvidencePack(
        incident={
            "number": 0,
            "title": scenario.title,
            "severity": min((f.severity for f in true_fires), default="SEV-3"),
            "status": "investigating",
            "started_at": started.isoformat(),
            "detected_at": started.isoformat(),
            "resolved_at": None,
            "description": "Evaluation replay scenario",
        },
        items=[_pack_item(i) for i in items[:40]],
        correlation=correlation,
        run_id=None,
    )
    details = {
        "mode": "replay",
        "alerts_fired": [
            {
                "rule": f.rule,
                "service": f.service,
                "at_offset_s": (f.at - T0).total_seconds(),
                "false_positive": f in false_fires,
            }
            for f in fired
        ],
        "candidates": correlation["candidate_causes"],
        "sufficiency": suff.as_dict(),
        "gaps": correlation["gaps"],
        "contradictions": correlation["contradictions"],
        "selected_evidence": sorted(selected),
        "expected_relevant": exp.relevant,
        "evidence_count": len(items),
        "duration_ms": round((time.perf_counter() - t_start) * 1000, 3),
    }
    return ReplayResult(m, details, pack, key_of_ref)


def _pack_item(e: analysis.EvidenceItem) -> PackItem:
    raw = f"{e.title}\n{json.dumps(e.data, default=str)[:4000]}"
    return PackItem(
        ref=e.ref,
        kind=e.kind,
        source="evaluation",
        service=e.service,
        time=e.occurred_at.isoformat() if e.occurred_at else None,
        title=redact_text(e.title, 300),
        summary="",
        excerpt=_excerpt(e.kind, e.data),
        suspicious=injection_scan(raw),
        anomalous=e.is_anomalous,
        flags=[],
    )
