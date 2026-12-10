import pytest

from app.modules.services.schemas import GoldenSignals
from app.modules.services.service import classify
from app.modules.telemetry.catalog import SIGNALS, build, selector


def test_selector_scopes_tenant_and_escapes_dots() -> None:
    sel = selector("sentinel_tenant", "demo", ["api.gateway", "order-service"])
    assert sel == 'sentinel_tenant="demo",service=~"api\\\\.gateway|order-service"'


@pytest.mark.parametrize("bad", ['x"}', "a|b", "svc) or vector(1", "", "UPPER CASE"])
def test_selector_rejects_injection(bad: str) -> None:
    with pytest.raises(ValueError):
        selector("sentinel_tenant", "demo", [bad])


def test_build_every_signal_contains_tenant_selector_and_clamps_window() -> None:
    for key in SIGNALS:
        q = build(key, tenant_label="sentinel_tenant", tenant="demo", services=None, window_seconds=5)
        assert 'sentinel_tenant="demo"' in q
        assert "[5s]" not in q
    with pytest.raises(ValueError):
        build("nope", tenant_label="sentinel_tenant", tenant="demo", services=None, window_seconds=60)


def test_classify_is_deterministic() -> None:
    assert classify(GoldenSignals(), {}, "application")[0] == "unknown"
    assert classify(GoldenSignals(up=0), {}, "application")[0] == "down"
    assert classify(GoldenSignals(error_rate=0.5), {}, "application")[0] == "down"
    status, reasons = classify(
        GoldenSignals(error_rate=0.0, latency_p95=5.0), {"demo-db": 0.3}, "application"
    )
    assert status == "degraded" and len(reasons) == 2
    assert classify(GoldenSignals(error_rate=0.0, latency_p95=0.05), {}, "application")[0] == "healthy"
