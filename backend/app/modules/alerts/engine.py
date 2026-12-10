"""Deterministic alert-rule evaluation (docs/architecture/DOMAIN_RULES.md §2).

One PromQL query per (signal, window) for all services of the tenant; per (rule, service) state machine
ok → pending → firing with hysteresis on resolve and explicit no-data handling.
"""

from __future__ import annotations

import operator
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.core.metrics import DETECTION_EVALUATIONS
from app.core.redis import get_redis
from app.modules.alerts import ingest
from app.modules.alerts.models import Alert, AlertRule, AlertRuleState
from app.modules.orgs import service as orgs
from app.modules.orgs.models import Organization
from app.modules.services.models import Service
from app.modules.telemetry import catalog
from app.modules.telemetry import service as telemetry

log = get_logger(__name__)

COMPARATORS: dict[str, Callable[[float, float], bool]] = {
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}
SYMBOL = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}


def breach(value: float, comparator: str, threshold: float) -> bool:
    return COMPARATORS[comparator](value, threshold)


def fmt(value: float | None, signal: str) -> str:
    if value is None:
        return "no data"
    unit = catalog.SIGNALS[signal].unit if signal in catalog.SIGNALS else ""
    if unit == "ratio":
        return f"{value:.1%}"
    if unit == "seconds":
        return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.2f} s"
    if unit == "bytes":
        return f"{value / 1024 / 1024:.0f} MiB"
    return f"{value:.2f}"


@dataclass
class Transition:
    state: str
    fire: bool = False
    still_firing: bool = False
    resolve: bool = False
    no_data_alert: bool = False
    clear_no_data: bool = False


def step(
    st: AlertRuleState,
    value: float | None,
    rule: AlertRule,
    t: datetime,
    *,
    resolve_after: int,
    no_data_after: int,
) -> Transition:
    """Pure state transition for one (rule, service) pair. Mutates ``st`` counters/timestamps."""
    st.last_evaluated_at = t
    if value is None:
        st.no_data_count += 1
        return Transition(st.state, no_data_alert=rule.alert_on_no_data and st.no_data_count == no_data_after)
    had_no_data = st.no_data_count >= no_data_after
    st.no_data_count = 0
    st.last_value = value
    is_breach = breach(value, rule.comparator, rule.threshold)
    tr = Transition(st.state, clear_no_data=had_no_data and rule.alert_on_no_data)
    if st.state == "ok":
        if is_breach:
            if rule.for_seconds == 0:
                st.state, st.firing_since, st.pending_since = "firing", t, t
                tr.fire = True
            else:
                st.state, st.pending_since = "pending", t
        st.clear_count = 0
    elif st.state == "pending":
        if not is_breach:
            st.state, st.pending_since = "ok", None
        elif st.pending_since is not None and (t - st.pending_since).total_seconds() >= rule.for_seconds:
            st.state, st.firing_since = "firing", t
            tr.fire = True
    elif st.state == "firing":
        if is_breach:
            st.clear_count = 0
            tr.still_firing = True
        else:
            st.clear_count += 1
            if st.clear_count >= resolve_after:
                st.state, st.pending_since, st.firing_since, st.clear_count = "ok", None, None, 0
                tr.resolve = True
            else:
                tr.still_firing = True  # hysteresis: keep alert open until N clear evaluations
    tr.state = st.state
    return tr


@dataclass
class EvalSummary:
    rules: int = 0
    pairs: int = 0
    fired: int = 0
    resolved: int = 0
    no_data: int = 0
    skipped_reason: str | None = None
    incidents: list[str] = field(default_factory=list)


async def _values(
    tel: telemetry.Telemetry, signal: str, window: int, names: list[str]
) -> tuple[dict[str, float | None], dict[str, str]]:
    """Per-service value (worst dependency for edge signals) and, for edge signals, the worst target."""
    per: dict[str, float | None] = {}
    worst_target: dict[str, str] = {}
    spec = catalog.SIGNALS[signal]
    for labels, v in await tel.metric_instant(signal, names or None, window):
        svc = labels.get("service")
        if not svc or v is None or v != v:  # NaN guard
            continue
        prev = per.get(svc)
        worse = prev is None or (v > prev if spec.higher_is_worse else v < prev)
        if worse:
            per[svc] = v
            if "target" in labels:
                worst_target[svc] = labels["target"]
    return per, worst_target


async def evaluate_org(db: AsyncSession, org: Organization) -> EvalSummary:
    summary = EvalSummary()
    lock = f"lock:detect:{org.id}"
    try:
        if not await get_redis().set(lock, "1", nx=True, ex=55):
            summary.skipped_reason = "evaluation already running"
            return summary
    except Exception:  # noqa: S110 - Redis down: evaluate anyway (dedup still protects correctness)
        pass
    try:
        return await _evaluate(db, org, summary)
    finally:
        try:
            await get_redis().delete(lock)
        except Exception:  # noqa: S110
            pass


async def _evaluate(db: AsyncSession, org: Organization, summary: EvalSummary) -> EvalSummary:
    rules = list(
        (
            await db.execute(select(AlertRule).where(AlertRule.org_id == org.id, AlertRule.enabled.is_(True)))
        ).scalars()
    )
    summary.rules = len(rules)
    if not rules:
        return summary
    services = {
        s.id: s for s in (await db.execute(select(Service).where(Service.org_id == org.id))).scalars()
    }
    apps = [s for s in services.values() if s.kind == "application"]
    if not services:
        return summary
    states = {
        (s.rule_id, s.service_id): s
        for s in (
            await db.execute(select(AlertRuleState).where(AlertRuleState.rule_id.in_([r.id for r in rules])))
        ).scalars()
    }
    policy = orgs.alert_policy(org)
    t = datetime.now(UTC)
    tel = await telemetry.for_org(db, org)
    cache: dict[tuple[str, int], tuple[dict[str, float | None], dict[str, str]]] = {}
    try:
        names = [s.name for s in apps]
        for key in sorted({(r.signal, r.window_seconds) for r in rules}):
            try:
                cache[key] = await _values(tel, key[0], key[1], names)
            except UpstreamUnavailable as exc:
                DETECTION_EVALUATIONS.labels("telemetry_unavailable").inc()
                summary.skipped_reason = str(exc)
                return summary  # never treat a backend outage as "no data" for every service
    finally:
        await tel.aclose()

    # Firing signals are ingested after the pass, deepest dependency first, so that a cascade groups into
    # one incident regardless of rule or service order: each caller's alert then finds the open incident
    # of the callee next to it (grouping links an alert to an incident on the same or a neighbouring service).
    depth = await dependency_depths(db, org.id)
    firing: list[tuple[int, int, str, ingest.AlertSignal, AlertRuleState]] = []
    for rule_index, rule in enumerate(rules):
        targets = (
            [services[rule.service_id]] if rule.service_id in services else ([] if rule.service_id else apps)
        )
        values, worst = cache[(rule.signal, rule.window_seconds)]
        for svc in targets:
            summary.pairs += 1
            st = states.get((rule.id, svc.id))
            if st is None:
                st = AlertRuleState(
                    org_id=org.id,
                    rule_id=rule.id,
                    service_id=svc.id,
                    state="ok",
                    clear_count=0,
                    no_data_count=0,
                )
                db.add(st)
                states[(rule.id, svc.id)] = st
            value = values.get(svc.name)
            tr = step(
                st,
                value,
                rule,
                t,
                resolve_after=policy.resolve_after_evaluations,
                no_data_after=policy.no_data_evaluations,
            )
            DETECTION_EVALUATIONS.labels(
                "breach" if tr.state != "ok" else "ok" if value is not None else "no_data"
            ).inc()
            sig = _signal(rule, svc, value, worst.get(svc.name), st)
            if tr.fire or tr.still_firing:
                firing.append((depth.get(svc.id, 0), rule_index, svc.name, sig, st))
            elif tr.resolve and st.alert_id:
                alert = await db.get(Alert, st.alert_id)
                if alert is not None and await ingest.resolve(db, alert, at=t):
                    summary.resolved += 1
                st.alert_id = None
            if tr.no_data_alert:
                summary.no_data += 1
                await ingest.ingest(db, org, _no_data_signal(rule, svc, policy.no_data_evaluations))
            if tr.clear_no_data:
                await ingest.resolve_by_signal(
                    db, org, _no_data_signal(rule, svc, policy.no_data_evaluations), t
                )
        rule.last_evaluated_at = t

    for _depth, _rule_index, _name, sig, st in sorted(firing, key=lambda f: f[:3]):
        out = await ingest.ingest(db, org, sig)
        st.alert_id = out.alert.id
        if out.created:
            summary.fired += 1
            if out.incident_id:
                summary.incidents.append(str(out.incident_id))
    return summary


async def dependency_depths(db: AsyncSession, org_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Longest call chain below each service (0 = calls nothing). Cycles are cut where they close."""
    from app.modules.services import service as services_svc

    callees: dict[uuid.UUID, set[uuid.UUID]] = {}
    for e in await services_svc.edges(db, org_id):
        callees.setdefault(e.source_service_id, set()).add(e.target_service_id)
    memo: dict[uuid.UUID, int] = {}

    def visit(node: uuid.UUID, path: frozenset[uuid.UUID]) -> int:
        if node in memo:
            return memo[node]
        below = [visit(c, path | {node}) + 1 for c in callees.get(node, ()) if c not in path and c != node]
        memo[node] = max(below, default=0)
        return memo[node]

    for n in list(callees):
        visit(n, frozenset())
    return memo


def _signal(
    rule: AlertRule, svc: Service, value: float | None, target: str | None, st: AlertRuleState
) -> ingest.AlertSignal:
    label = catalog.SIGNALS[rule.signal].label
    where = f" → {target}" if target else ""
    title = f"{svc.name}{where}: {label} {fmt(value, rule.signal)} {SYMBOL[rule.comparator]} {fmt(rule.threshold, rule.signal)}"
    return ingest.AlertSignal(
        source="sentinel_rules",
        key=str(rule.id),
        title=f"{rule.name} — {title}",
        description=rule.description,
        base_severity=rule.severity,
        service_id=svc.id,
        rule_id=rule.id,
        signal=rule.signal,
        value=value,
        threshold=rule.threshold,
        comparator=rule.comparator,
        labels={"alertname": rule.name, "signal": rule.signal, **rule.labels},
        annotations={"target": target} if target else {},
        starts_at=st.pending_since or st.firing_since,
        auto_incident=rule.auto_create_incident,
    )


def _no_data_signal(rule: AlertRule, svc: Service, n: int) -> ingest.AlertSignal:
    return ingest.AlertSignal(
        source="sentinel_rules",
        key=f"no_data:{rule.signal}",
        title=f"{svc.name}: telemetry missing for {catalog.SIGNALS[rule.signal].label}",
        description=f"No data for {n} consecutive evaluations of rule '{rule.name}'. Telemetry may be dropped.",
        base_severity="SEV-4",
        service_id=svc.id,
        signal="telemetry_missing",
        labels={"alertname": "telemetry_missing", "signal": rule.signal},
        auto_incident=False,
    )


async def preview(db: AsyncSession, org: Organization, rule: AlertRule) -> dict[str, object]:
    """Evaluate a rule now (no state change, no alert)."""
    services = list((await db.execute(select(Service).where(Service.org_id == org.id))).scalars())
    targets = [
        s for s in services if (s.id == rule.service_id if rule.service_id else s.kind == "application")
    ]
    tel = await telemetry.for_org(db, org)
    names = [s.name for s in targets]
    promql = tel.promql(rule.signal, names or None, rule.window_seconds)
    try:
        values, _ = await _values(tel, rule.signal, rule.window_seconds, names)
        ok, detail = True, None
    except UpstreamUnavailable as exc:
        values, ok, detail = {}, False, str(exc)
    finally:
        await tel.aclose()
    results = [
        {
            "service": s.name,
            "value": values.get(s.name),
            "breach": values.get(s.name) is not None
            and breach(values[s.name], rule.comparator, rule.threshold),  # type: ignore[arg-type]
        }
        for s in targets
    ]
    return {
        "promql": promql,
        "evaluated_at": datetime.now(UTC),
        "results": results,
        "telemetry_available": ok,
        "detail": detail,
    }


def group_states_by_rule(states: list[AlertRuleState]) -> dict[uuid.UUID, list[AlertRuleState]]:
    out: dict[uuid.UUID, list[AlertRuleState]] = defaultdict(list)
    for s in states:
        out[s.rule_id].append(s)
    return out
