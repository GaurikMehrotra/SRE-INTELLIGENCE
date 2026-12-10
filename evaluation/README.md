# SENTINEL evaluation harness

Versioned scenario datasets that measure detection, correlation and AI grounding.

```
evaluation/
  datasets/v1/manifest.json        dataset metadata + ordered scenario ids
  datasets/v1/scenarios/*.json     one scenario per file (schema: backend/app/modules/evaluation/dataset.py)
  tools/generate_v1.py             regenerates the v1 JSON from compact definitions
```

## Scenario

Each scenario describes one failure twice:

* `chaos_scenario` — the fault the chaos controller injects into the demo environment (**live mode**);
* `replay` — seeded synthetic telemetry (metric series, log/trace/deployment events, telemetry gaps) that
  reproduces the fault's signature (**replay mode**);
* `expected` — ground truth: root-cause service and category, affected services, relevant evidence keys,
  whether the system should abstain, whether anything should be detected, detection deadline, and the
  incident timeline events that must appear.

## Modes

| | Replay | Live |
|---|---|---|
| Needs | nothing (pure Python) | demo stack: chaos controller, demo services, Prometheus/Loki/Tempo, Celery |
| Detection | production `alerts.engine.step` state machine over the seeded series with the default rules | real rule evaluation; time from fault injection to incident |
| Correlation | production `rank_candidates` / `assess_sufficiency` | the real correlation run on the incident |
| AI (optional) | production prompt → provider → repair → validation over the replay evidence pack | a real `hypotheses` analysis on the incident |
| Reproducible | bit-for-bit (except wall-clock timings) | no — real systems |

## Metrics

Detection rate, median time to detect, false-positive alerts, median context assembly time, root cause
ranked #1 / in top 3, cause category match, evidence precision / recall, correlation abstention
correctness, timeline completeness (live), AI citation accuracy, AI unsupported claims removed, AI
abstention correctness, AI top-hypothesis root-cause match, AI latency, tokens and cost.
Metrics that were not measured are `null`, never zero. Definitions: `backend/app/modules/evaluation/metrics.py`.

A scenario **passes** when every measured headline check succeeds (detected in time, no false-positive
alerts, correct abstention, correct root cause when one is expected, AI citation accuracy ≥ 0.9).

## Running

* UI: Evaluation dashboard → *New run* (replay or live, with or without AI).
* API: `POST /api/v1/orgs/{org_id}/evaluation/runs` `{"mode": "replay", "include_ai": false}`; poll
  `GET …/runs/{id}`; compare with `GET …/runs/compare?base=&target=`.
* CLI / CI (no database needed):

```bash
cd backend && python -m app.cli evaluate-replay --dataset v1 --min-pass-rate 0.9 --output /tmp/eval.json
```

## Current replay baseline (v1, deterministic stages, no AI)

15 / 16 scenarios pass. The known failure is `user-memory`: the only evidence is metrics (memory and
latency), and the sufficiency policy requires two *independent kinds* of evidence before naming a cause.
The system therefore abstains, which the dataset scores as overly conservative. This is intentional
policy, documented rather than tuned away.

## Adding a scenario

Add a definition to `tools/generate_v1.py` (or write the JSON by hand), regenerate, and run the unit test
`tests/unit/test_evaluation.py`. Never edit `expected` to match system output: ground truth comes from the
fault that was injected.
