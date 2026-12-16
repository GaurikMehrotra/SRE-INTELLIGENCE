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


def test_equal_scores_rank_the_callee_before_its_caller() -> None:
    # Two external dependencies seen through the same caller. 'aaa' calls 'zzz': its -0.1 for an unhealthy
    # dependency is offset by a log line (+0.05) and one of three error traces (+0.05), so both score 0.3.
    # 'zzz' failing explains 'aaa' failing and must rank first (name order would put 'aaa' first).
    evidence = [
        ev("E1", "metric", "gw", 30, signal="dependency_error_rate", target="aaa"),
        ev("E2", "metric", "gw", 30, signal="dependency_error_rate", target="zzz"),
        ev("E3", "log", "aaa", 30, anomalous=False),
        ev("E4", "trace", "gw", 30, culprit_service="aaa"),
        ev("E5", "trace", "gw", 30, culprit_service="gw"),
        ev("E6", "trace", "gw", 30, culprit_service="gw"),
    ]
    down = {"gw": {"aaa"}, "aaa": {"zzz"}}
    cands, _ = a.rank_candidates(evidence, downstream=down, onset=T0, external={"aaa", "zzz"})
    by = {c.service: c for c in cands}
    assert by["aaa"].score == by["zzz"].score
    order = [c.service for c in cands]
    assert order.index("zzz") < order.index("aaa")


def test_call_depths_handle_chains_and_cycles() -> None:
    assert a._call_depths({"gw": {"orders"}, "orders": {"pay"}, "pay": {"partner"}}) == {
        "partner": 0,
        "pay": 1,
        "orders": 2,
        "gw": 3,
    }
    cyc = a._call_depths({"a": {"b"}, "b": {"a"}})
    assert set(cyc) == {"a", "b"} and max(cyc.values()) == 1


def test_deploys_without_symptoms_are_context_and_do_not_stack() -> None:
    # Observed in the integration run: payment had a bad deploy, its rollback and a re-deploy in the half hour
    # before an unrelated fault on orders. Three +0.25 bonuses made symptom-free payment the top candidate.
    onset = T0 + timedelta(minutes=30)
    evidence = [
        ev("E1", "metric", "orders", 30, signal="error_rate"),
        ev("E2", "deployment", "payment", 8, score=0.3, anomalous=False),
        ev("E3", "deployment", "payment", 12, score=0.3, anomalous=False),
        ev("E4", "deployment", "payment", 20, score=0.3, anomalous=False),
    ]
    down = {"orders": {"payment"}}
    cands, _ = a.rank_candidates(evidence, downstream=down, onset=onset, external=set())
    assert [c.service for c in cands] == ["orders"]

    # With a symptom of its own, the deployed service is a candidate, but three deploys count once.
    one = [
        ev("E1", "metric", "pay", 30, signal="error_rate"),
        ev("E2", "deployment", "pay", 20, anomalous=False),
    ]
    three = [
        *one,
        ev("E3", "deployment", "pay", 8, anomalous=False),
        ev("E4", "deployment", "pay", 12, anomalous=False),
    ]
    s1 = a.rank_candidates(one, downstream={}, onset=onset, external=set())[0][0]
    s3 = a.rank_candidates(three, downstream={}, onset=onset, external=set())[0][0]
    assert s1.kind == s3.kind == "deployment" and s1.score == s3.score
    assert {"E2", "E3", "E4"} <= set(s3.supporting_refs)


def test_deploys_that_restore_an_earlier_version_are_not_a_cause() -> None:
    # Observed in a local integration run: payment had a bad deploy, its rollback and a same-version
    # re-deploy, then partner-api failed 12 minutes later. The rollback still earned payment the deploy
    # bonus, which ranked it above the real cause.
    onset = T0 + timedelta(minutes=30)
    change = ev("D1", "deployment", "pay", 5, anomalous=False, previous_version="2.2.9", version="2.3.0")
    rollback = ev("D2", "deployment", "pay", 8, anomalous=False, previous_version="2.3.0", version="2.2.9")
    redeploy = ev("D3", "deployment", "pay", 18, anomalous=False, previous_version="2.2.9", version="2.2.9")
    symptoms = [
        ev("E1", "metric", "pay", 30, signal="error_rate"),
        ev("E2", "metric", "partner", 30, signal="error_rate"),
    ]

    def top(deploys: list[a.EvidenceItem]) -> a.Candidate:
        cands, _ = a.rank_candidates([*symptoms, *deploys], downstream={}, onset=onset, external={"partner"})
        return cands[0]

    # Rolled back to the version running before the change window, with or without a re-deploy.
    for deploys in ([change, rollback], [change, rollback, redeploy]):
        assert top(deploys).service == "partner"

    # A re-deploy of the same version on its own changes nothing either.
    assert top([redeploy]).service == "partner"

    # A change that is still in place at onset keeps the bonus, as do deploys with unknown versions.
    assert top([change]).service == "pay" and top([change]).kind == "deployment"
    unknown = ev("D4", "deployment", "pay", 18, anomalous=False)
    assert top([unknown]).kind == "deployment"
