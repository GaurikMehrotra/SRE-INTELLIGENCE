"""Evaluation dataset integrity, replay determinism and metric maths."""

from __future__ import annotations

from app.modules.evaluation import dataset, metrics, replay


def test_dataset_v1_loads_and_covers_every_chaos_fault() -> None:
    ds = dataset.load("v1")
    assert len(ds.scenarios) == len(ds.manifest.scenarios) >= 15
    chaos = {s.chaos_scenario for s in ds.scenarios if s.chaos_scenario}
    for fault in (
        "increased_latency",
        "elevated_error_rate",
        "database_slowdown",
        "downstream_api_outage",
        "cpu_saturation",
        "memory_pressure",
        "connection_exhaustion",
        "network_degradation",
        "bad_deployment",
    ):
        assert fault in chaos
    assert any(s.expected.should_abstain for s in ds.scenarios)
    assert any(not s.expected.should_detect for s in ds.scenarios)


def test_replay_is_deterministic() -> None:
    sc = dataset.load("v1").get("bad-payment-deploy")
    a, b = replay.run(sc), replay.run(sc)
    strip = {"context_assembly_ms"}
    assert {k: v for k, v in a.metrics.items() if k not in strip} == {
        k: v for k, v in b.metrics.items() if k not in strip
    }
    assert a.details["candidates"] == b.details["candidates"]


def test_replay_identifies_bad_deploy_and_abstains_on_compound_failure() -> None:
    ds = dataset.load("v1")
    bad = replay.run(ds.get("bad-payment-deploy"))
    assert bad.metrics["detected"] == 1.0 and bad.metrics["false_positive_alerts"] == 0
    assert bad.metrics["top1_root_cause"] == 1.0 and bad.metrics["cause_kind_match"] == 1.0
    assert bad.pack is not None and bad.pack.sufficient
    compound = replay.run(ds.get("multiple-failures"))
    assert compound.metrics["abstention_correct"] == 1.0
    assert not compound.details["sufficiency"]["sufficient"]
    benign = replay.run(ds.get("benign-deploy"))
    assert benign.metrics["false_positive_alerts"] == 0 and benign.metrics["detected"] is None


def test_prompt_injection_evidence_is_flagged_suspicious() -> None:
    r = replay.run(dataset.load("v1").get("prompt-injection-logs"))
    assert r.pack is not None
    assert any(i.suspicious for i in r.pack.items if r.key_of_ref.get(i.ref) == "log-injection")


def test_metric_helpers() -> None:
    assert metrics.precision_recall({"a", "b"}, {"a", "c"}) == (0.5, 0.5)
    assert metrics.precision_recall(set(), {"a"}) == (0.0, 0.0)
    assert metrics.precision_recall({"a"}, set()) == (None, None)
    assert metrics.rank_metrics(["x", "y"], ["errors", "latency"], "y", ["latency"]) == {
        "top1_root_cause": 0.0,
        "top3_root_cause": 1.0,
        "cause_kind_match": 0.0,
    }
    ai = metrics.ai_metrics(
        {"abstained": False, "hypotheses": [{"statement": "payment-service deploy broke /charge"}]},
        [{"code": "unknown_evidence_ref"}, {"code": "uncited_observation"}],
        cited_total=3,
        expected_service="payment-service",
        should_abstain=False,
    )
    assert ai == {
        "ai_citation_accuracy": 0.75,
        "ai_unsupported_claims": 1.0,
        "ai_abstention_correct": 1.0,
        "ai_root_cause_match": 1.0,
    }
    summary = metrics.aggregate(
        [
            {"status": "passed", "category": "a", "metrics": {"detected": 1.0, "detection_seconds": 60.0}},
            {"status": "failed", "category": "a", "metrics": {"detected": 0.0, "detection_seconds": None}},
        ]
    )
    assert summary["pass_rate"] == 0.5 and summary["metrics"]["detected"] == 0.5
    assert summary["metrics"]["detection_seconds"] == 60.0 and summary["metrics"]["ai_tokens"] is None
    rows = {r["metric"]: r for r in metrics.compare(summary, {"metrics": {"detected": 1.0}})}
    assert rows["detected"]["verdict"] == "better" and rows["ai_tokens"]["verdict"] == "n/a"
