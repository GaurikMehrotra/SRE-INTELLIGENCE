from datetime import UTC, datetime, timedelta

from app.modules.correlation import analysis as a

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def series(base: float, spike: float, at: int = 30, n: int = 60) -> list[tuple[float, float]]:
    return [
        ((T0 + timedelta(minutes=i)).timestamp(), spike if i >= at else base + (0.001 * (i % 3)))
        for i in range(n)
    ]


def test_detects_spike_with_onset_and_ignores_flat_series() -> None:
    split = T0 + timedelta(minutes=28)
    an = a.detect_anomaly("orders", "error_rate", "ratio", series(0.01, 0.4), split)
    assert an and an.anomalous and an.onset == T0 + timedelta(minutes=30) and an.zscore >= 3
    flat = a.detect_anomaly("orders", "error_rate", "ratio", series(0.01, 0.011), split)
    assert flat and not flat.anomalous
    drop = a.detect_anomaly("gw", "request_rate", "rps", series(50, 5), split, higher_is_worse=False)
    assert drop and drop.anomalous and drop.direction == "down"


def ev(ref, kind, svc, minute, score=0.8, anomalous=True, **data):
    return a.EvidenceItem(
        ref, kind, svc, f"{kind} {svc}", T0 + timedelta(minutes=minute), score, anomalous, data
    )


def test_origin_ranked_first_and_late_deploy_is_a_contradiction() -> None:
    evidence = [
        ev("E1", "metric", "payment", 30, signal="error_rate"),
        ev("E2", "metric", "gateway", 31, signal="error_rate"),
        ev("E3", "deployment", "payment", 27, score=0.3, anomalous=False),
        ev("E4", "trace", "gateway", 31, culprit_service="payment"),
        ev("E5", "deployment", "gateway", 40, score=0.3, anomalous=False),
    ]
    down = {"gateway": {"payment"}, "payment": {"db"}}
    cands, contra = a.rank_candidates(
        evidence, downstream=down, onset=T0 + timedelta(minutes=30), external=set()
    )
    assert cands[0].service == "payment" and cands[0].kind == "deployment"
    assert {"E1", "E3", "E4"} <= set(cands[0].supporting_refs)
    assert any("after the anomaly onset" in c["detail"] for c in contra)
    suff = a.assess_sufficiency(evidence, cands, [], contra)
    assert suff.sufficient and suff.confidence in ("high", "medium")


def test_insufficient_without_candidates_or_with_backend_gap() -> None:
    assert not a.assess_sufficiency([], [], [], []).sufficient
    evidence = [ev("E1", "metric", "orders", 30, signal="error_rate")]
    cands, contra = a.rank_candidates(evidence, downstream={}, onset=T0, external=set())
    gaps = [{"kind": "backend_unavailable", "detail": "Tempo unavailable"}]
    s = a.assess_sufficiency(evidence, cands, gaps, contra)
    assert not s.sufficient and any("unavailable" in r for r in s.reasons)


def test_log_signature_strips_ids() -> None:
    assert a.log_signature('{"message": "order 12345 failed for abcdef1234"}') == "order # failed for #"
