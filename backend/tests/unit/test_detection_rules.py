from datetime import UTC, datetime, timedelta

from app.modules.alerts import severity as sev
from app.modules.alerts.engine import step
from app.modules.alerts.models import AlertRule, AlertRuleState
from app.modules.incidents import state_machine


def _rule(**kw) -> AlertRule:
    base = dict(signal="error_rate", comparator="gt", threshold=0.05, for_seconds=60, alert_on_no_data=True)
    return AlertRule(**{**base, **kw})


def test_state_machine_pending_firing_and_hysteresis() -> None:
    rule, st, t0 = _rule(), AlertRuleState(state="ok", clear_count=0, no_data_count=0), datetime.now(UTC)
    kw = dict(resolve_after=2, no_data_after=3)
    assert step(st, 0.2, rule, t0, **kw).state == "pending"
    assert not step(st, 0.2, rule, t0 + timedelta(seconds=30), **kw).fire
    tr = step(st, 0.2, rule, t0 + timedelta(seconds=60), **kw)
    assert tr.fire and st.state == "firing"
    assert step(st, 0.01, rule, t0 + timedelta(seconds=90), **kw).still_firing  # first clear: keep open
    tr = step(st, 0.01, rule, t0 + timedelta(seconds=120), **kw)
    assert tr.resolve and st.state == "ok"


def test_pending_clears_without_firing_and_zero_for_fires_immediately() -> None:
    st, t = AlertRuleState(state="ok", clear_count=0, no_data_count=0), datetime.now(UTC)
    rule = _rule()
    step(st, 0.2, rule, t, resolve_after=2, no_data_after=3)
    assert step(st, 0.0, rule, t, resolve_after=2, no_data_after=3).state == "ok"
    st2 = AlertRuleState(state="ok", clear_count=0, no_data_count=0)
    assert step(st2, 0.2, _rule(for_seconds=0), t, resolve_after=2, no_data_after=3).fire


def test_no_data_keeps_state_and_alerts_once() -> None:
    st, t, rule = AlertRuleState(state="firing", clear_count=0, no_data_count=0), datetime.now(UTC), _rule()
    flags = [step(st, None, rule, t, resolve_after=2, no_data_after=3).no_data_alert for _ in range(5)]
    assert flags == [False, False, True, False, False] and st.state == "firing"
    assert step(st, 0.2, rule, t, resolve_after=2, no_data_after=3).clear_no_data


def test_severity_bumps_are_capped() -> None:
    r = sev.classify(
        sev.SeverityInput(
            base="SEV-3",
            tier=1,
            signal="error_rate",
            value=0.5,
            threshold=0.05,
            comparator="gt",
            impacted_services=4,
        )
    )
    assert r.severity == "SEV-1" and r.bump == 2 and len(r.reasons) == 5
    assert (
        sev.classify(
            sev.SeverityInput(
                base="SEV-2", tier=3, signal="cpu_usage", value=0.9, threshold=0.85, comparator="gt"
            )
        ).severity
        == "SEV-2"
    )
    assert (
        sev.classify(
            sev.SeverityInput(base="SEV-3", signal="availability", value=0.2, threshold=0.95, comparator="lt")
        ).severity
        == "SEV-2"
    )
    assert sev.from_label("critical") == "SEV-1" and sev.from_label("warning") == "SEV-3"
    assert sev.from_label("SEV-2") == "SEV-2" and sev.from_label("weird") == "SEV-3"


def test_incident_transitions() -> None:
    assert state_machine.check("triggered", "acknowledged").allowed
    assert not state_machine.check("triggered", "closed").allowed
    resolve = state_machine.check("investigating", "resolved")
    assert resolve.allowed and resolve.needs_resolution_summary
    reopen = state_machine.check("resolved", "investigating")
    assert reopen.is_reopen and reopen.needs_reason and reopen.permission.value == "incidents:command"
    assert state_machine.allowed_targets("closed") == []
