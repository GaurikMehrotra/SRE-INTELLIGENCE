"""Live mode: inject the scenario's real fault through the chaos controller into the demo environment and
measure what the running platform does — detection, grouping, correlation, timeline and (optionally) AI.

Needs the demo stack: chaos controller, demo services, Prometheus/Loki/Tempo, Celery workers.
Each scenario is cleaned up (faults cleared, evaluation incident resolved) before the next one starts.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select

from app.core.db import rows_to_dict, session_scope
from app.core.logging import get_logger
from app.modules.actions.service import sandbox_target
from app.modules.ai import service as ai
from app.modules.ai.models import AIAnalysis, AIRequest
from app.modules.alerts.models import Alert
from app.modules.correlation import service as correlation
from app.modules.correlation.models import CorrelationRun
from app.modules.evaluation import metrics
from app.modules.evaluation.dataset import Scenario
from app.modules.incidents import service as incidents
from app.modules.incidents.models import Incident, IncidentEvent, IncidentEvidence
from app.modules.orgs.models import Organization
from app.modules.services.models import Service

log = get_logger(__name__)
Sleep = Callable[[float], Awaitable[None]]


@dataclass
class LiveConfig:
    fault_duration_seconds: int = 600
    poll_seconds: float = 10.0
    correlation_timeout_seconds: int = 240
    cooldown_seconds: int = 120
    include_ai: bool = True


class LiveUnavailable(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def evidence_key(e: IncidentEvidence, svc: str | None, scenario: Scenario) -> str:
    if e.kind == "metric":
        sig, tgt = e.data.get("signal"), e.data.get("target")
        return f"metric:{svc}:{sig}" + (f":{tgt}" if tgt else "")
    for ev in scenario.replay.events:  # map live evidence to the dataset's event keys by kind + service
        if ev.kind == e.kind and ev.service == svc:
            return ev.key
    return f"{e.kind}:{svc}"


async def _chaos(
    http: httpx.AsyncClient, base: str, token: str | None, path: str, body: dict[str, Any]
) -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = await http.post(f"{base}{path}", json=body, headers=headers)
    if r.status_code >= 400:
        raise LiveUnavailable(f"chaos controller {path} → HTTP {r.status_code}: {r.text[:200]}")


async def run(
    org_id: uuid.UUID,
    scenario: Scenario,
    cfg: LiveConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Sleep = asyncio.sleep,
) -> tuple[dict[str, float | None], dict[str, Any], uuid.UUID | None]:
    exp = scenario.expected
    if scenario.chaos_scenario is None and exp.should_detect:
        raise LiveUnavailable("scenario has no chaos fault to inject")
    async with session_scope(org_id=org_id) as db:
        target = await sandbox_target(db, org_id)
        names = {
            s.name for s in (await db.execute(select(Service).where(Service.org_id == org_id))).scalars()
        }
    if target is None:
        raise LiveUnavailable("No sandbox/chaos controller is configured for this organisation")
    missing = sorted(set(exp.affected_services) - names)
    if missing:
        raise LiveUnavailable(f"Services missing from the registry: {', '.join(missing)}")
    base, token = target
    details: dict[str, Any] = {"mode": "live", "chaos_scenario": scenario.chaos_scenario}
    m: dict[str, float | None] = {k: None for k in metrics.METRICS}
    inc_id: uuid.UUID | None = None
    t_start = now()
    async with httpx.AsyncClient(timeout=20.0, transport=transport) as http:
        try:
            if scenario.chaos_scenario:
                await _chaos(
                    http,
                    base,
                    token,
                    f"/scenarios/{scenario.chaos_scenario}/start",
                    {"duration_seconds": cfg.fault_duration_seconds},
                )
            deadline = t_start + timedelta(seconds=exp.max_detection_seconds + 60)
            inc: Incident | None = None
            while now() < deadline:
                await sleep(cfg.poll_seconds)
                inc = await _find_incident(org_id, t_start, set(exp.affected_services))
                if inc is not None or (not exp.should_detect and now() >= deadline - timedelta(seconds=5)):
                    break
            m["false_positive_alerts"] = float(
                await _false_alerts(org_id, t_start, set(exp.affected_services))
            )
            if inc is None:
                m["detected"] = 0.0 if exp.should_detect else None
                details["incident"] = None
                return m, details, None
            inc_id = inc.id
            det_s = (inc.detected_at - t_start).total_seconds()
            m["detection_seconds"] = round(det_s, 1)
            m["detected"] = float(det_s <= exp.max_detection_seconds) if exp.should_detect else None
            details["incident"] = {"id": str(inc.id), "number": inc.number, "title": inc.title}

            run = await _wait_correlation(org_id, inc.id, cfg, sleep)
            if run is None:
                details["correlation"] = "timed out"
            else:
                await _score_correlation(org_id, inc.id, run, scenario, m, details)
            if cfg.include_ai:
                await _score_ai(org_id, inc.id, scenario, m, details)
            async with session_scope(org_id=org_id) as db:
                kinds = set(
                    (
                        await db.execute(
                            select(IncidentEvent.kind).where(IncidentEvent.incident_id == inc.id)
                        )
                    ).scalars()
                )
            if exp.timeline_kinds:
                m["timeline_completeness"] = round(
                    len(kinds & set(exp.timeline_kinds)) / len(exp.timeline_kinds), 4
                )
            details["timeline_kinds"] = sorted(kinds)
            return m, details, inc_id
        finally:
            try:
                await _chaos(http, base, token, "/scenarios/stop-all", {})
            except (LiveUnavailable, httpx.HTTPError) as exc:
                log.warning("evaluation_cleanup_failed", error=str(exc))
            if inc_id is not None:
                await _resolve(org_id, inc_id, scenario.id)
            await sleep(cfg.cooldown_seconds)


async def _find_incident(org_id: uuid.UUID, since: datetime, affected: set[str]) -> Incident | None:
    async with session_scope(org_id=org_id) as db:
        rows = list(
            (
                await db.execute(
                    select(Incident)
                    .where(Incident.org_id == org_id, Incident.created_at >= since)
                    .order_by(Incident.created_at)
                )
            ).scalars()
        )
        for inc in rows:
            svcs = {s.name for s, _ in await incidents.incident_service_names(db, inc.id)}
            if svcs & affected or not affected:
                db.expunge(inc)
                return inc
    return None


async def _false_alerts(org_id: uuid.UUID, since: datetime, affected: set[str]) -> int:
    async with session_scope(org_id=org_id) as db:
        rows = (
            await db.execute(
                select(Service.name)
                .select_from(Alert)
                .join(Service, Service.id == Alert.service_id, isouter=True)
                .where(Alert.org_id == org_id, Alert.starts_at >= since)
            )
        ).all()
    return sum(1 for (name,) in rows if name not in affected)


async def _wait_correlation(
    org_id: uuid.UUID, incident_id: uuid.UUID, cfg: LiveConfig, sleep: Sleep
) -> CorrelationRun | None:
    deadline = time.monotonic() + cfg.correlation_timeout_seconds
    scheduled = False
    while time.monotonic() < deadline:
        async with session_scope(org_id=org_id) as db:
            run = await correlation.latest_succeeded(db, incident_id)
            if run is not None:
                db.expunge(run)
                return run
            pending = (
                await db.execute(
                    select(CorrelationRun.id).where(
                        CorrelationRun.incident_id == incident_id,
                        CorrelationRun.status.in_(("queued", "running")),
                    )
                )
            ).first()
            if pending is None and not scheduled:
                inc = await db.get(Incident, incident_id)
                assert inc is not None
                await correlation.schedule(db, org_id, inc, trigger="evaluation", requested_by=None)
                scheduled = True
        await sleep(cfg.poll_seconds)
    return None


async def _score_correlation(
    org_id: uuid.UUID,
    incident_id: uuid.UUID,
    run: CorrelationRun,
    scenario: Scenario,
    m: dict[str, float | None],
    details: dict[str, Any],
) -> None:
    exp = scenario.expected
    cands = run.candidate_causes or []
    m.update(
        metrics.rank_metrics(
            [str(c.get("service")) for c in cands],
            [str(c.get("kind")) for c in cands],
            exp.root_cause_service,
            exp.root_cause_kinds,
        )
    )
    m["context_assembly_ms"] = float(run.duration_ms) if run.duration_ms is not None else None
    sufficient = bool((run.sufficiency or {}).get("sufficient"))
    m["abstention_correct"] = float((not sufficient) == exp.should_abstain)
    async with session_scope(org_id=org_id) as db:
        rows = list(
            (
                await db.execute(select(IncidentEvidence).where(IncidentEvidence.incident_id == incident_id))
            ).scalars()
        )
        svc_names = rows_to_dict(
            (await db.execute(select(Service.id, Service.name).where(Service.org_id == org_id))).all()
        )
    key_of = {e.ref: evidence_key(e, svc_names.get(e.service_id), scenario) for e in rows}
    support = cands[0].get("supporting_refs", []) if cands and sufficient else []
    selected = {key_of[r] for r in support if r in key_of}
    m["evidence_precision"], m["evidence_recall"] = metrics.precision_recall(selected, exp.relevant)
    details.update(
        candidates=cands[:5],
        sufficiency=run.sufficiency,
        gaps=[g.get("detail") for g in run.gaps][:15],
        selected_evidence=sorted(selected),
        expected_relevant=exp.relevant,
        evidence_count=len(rows),
    )


async def _score_ai(
    org_id: uuid.UUID,
    incident_id: uuid.UUID,
    scenario: Scenario,
    m: dict[str, float | None],
    details: dict[str, Any],
) -> None:
    async with session_scope(org_id=org_id) as db:
        cfg = await ai.registry.resolve_config(db, org_id)
        if not cfg.enabled:
            details["ai"] = "skipped: no LLM provider configured"
            return
        a = AIAnalysis(
            org_id=org_id,
            incident_id=incident_id,
            purpose="hypotheses",
            question="Evaluation run: what is the most likely origin of this incident?",
            status="pending",
            created_at=now(),
        )
        db.add(a)
        await db.flush()
        org = await db.get(Organization, org_id)
        assert org is not None
        a = await ai.execute(db, org, a.id)
        req = await db.get(AIRequest, a.ai_request_id) if a.ai_request_id else None
        issues = list(req.validation_issues) if req else []
        output = a.output if a.status in ("completed", "abstained") else None
        m.update(
            metrics.ai_metrics(
                output,
                issues,
                cited_total=len(a.evidence_refs),
                expected_service=scenario.expected.root_cause_service,
                should_abstain=scenario.expected.should_abstain,
            )
        )
        if req:
            m["ai_latency_ms"] = float(req.latency_ms or 0)
            m["ai_cost_usd"] = float(req.cost_usd)
            m["ai_tokens"] = float(req.input_tokens + req.output_tokens)
        details["ai"] = {"analysis_id": str(a.id), "status": a.status, "issues": issues[:20]}


async def _resolve(org_id: uuid.UUID, incident_id: uuid.UUID, scenario_id: str) -> None:
    async with session_scope(org_id=org_id) as db:
        inc = await db.get(Incident, incident_id)
        if inc is None or inc.status in ("resolved", "closed"):
            return
        prev, inc.status, inc.resolved_at = inc.status, "resolved", now()
        await incidents.add_event(
            db,
            inc,
            "status_changed",
            f"Resolved by the evaluation harness after scenario {scenario_id} was cleared",
            actor_label="SENTINEL evaluation",
            data={"from": prev, "to": "resolved"},
        )
