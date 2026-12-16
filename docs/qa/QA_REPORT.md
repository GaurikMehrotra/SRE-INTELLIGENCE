# QA report: final validation (Phases 16–22)

Date: 2026-12-10. Branch `archive/sentinel-platform`. Every number below comes from a run recorded in this
repository or in CI. Nothing is estimated or extrapolated, and nothing here is a certification.

| Area | Document |
|---|---|
| Implementation audit, defects found and fixed, known issues | [AUDIT.md](AUDIT.md) |
| Integration with a real observability stack (Phase 19) | [INTEGRATION.md](INTEGRATION.md), raw results [integration-results-2026-12-10.json](integration-results-2026-12-10.json) |
| API performance | [PERFORMANCE.md](PERFORMANCE.md) |
| Security model and threat model | [../security/SECURITY_MODEL.md](../security/SECURITY_MODEL.md) |

## 1. Test execution summary

| Suite | Where | Result |
|---|---|---|
| Backend unit + integration (pytest, real PostgreSQL 16 with RLS and Redis) | Local and CI | **108 passed, 0 failed** |
| Backend static checks: ruff, ruff format, mypy (138 source files), Bandit (`-ll`) | Local and CI | Clean |
| Dependency audit: pip-audit (backend, demo), `npm audit` (frontend) | CI; npm also local | 0 known vulnerabilities |
| Filesystem and secret scan (Trivy); container images build | CI | Clean; images build |
| Database migrations: upgrade, downgrade, re-upgrade, `alembic check` | Local | OK |
| Deterministic replay evaluation, dataset v1 (CI gate ≥ 0.9) | Local and CI | **15/16 (0.9375)**; the one miss is a deliberate abstention (AUDIT K1) |
| Frontend lint, type-check, production build | Local and CI | Pass |
| Playwright end-to-end: auth, tenancy, incident journey, alert rules, layout + accessibility sweep (20 pages × 3 viewports × 2 themes, axe: no serious or critical violations) | Local, against the integration stack | **12/12 passed** |
| Integration scenarios against real Prometheus, Alertmanager, Loki, Tempo and OTel Collector | Local, sandboxed | 5/5 scenarios completed end to end; root cause ranked first in 4/5 (INTEGRATION §3) |
| Terraform fmt + validate | CI | Pass |

CI (`.github/workflows/ci.yml`) passed on commit `ed18cfc`: the backend, frontend, demo, Terraform,
security-scan and container-image jobs all succeeded. The Playwright job in CI is opt-in (manual run or a
`run-e2e` PR label) and was skipped there; it was run locally, as listed above.

## 2. Defects

16 defects were found and fixed during validation. Each has a regression test, or a check that fails on the old
code where a test isn't possible. Full detail is in [AUDIT.md](AUDIT.md) §1.

| Severity | Count | Defects |
|---|---|---|
| Critical | 1 | D1 vulnerable dependencies (PyJWT and others) |
| High | 6 | D2 SSRF via integration URLs; D3 audit log updatable; D4 CI never passing; D11 cascade split across incidents; D13 post-commit jobs enqueued before commit; D15 stacked deployment scores |
| Medium | 5 | D5 org-slug race; D6 demo health URLs; D7 mobile overflow; D8 contrast and keyboard access; D12 alphabetical tie-break |
| Low | 4 | D9 unescaped `LIKE` wildcards; D10 demo import after the OTel upgrade; D14 bind addresses; D16 run-together rationale text |

D11–D16 were found only by running against real telemetry (Phase 19). None of them showed up in unit or
replay tests.

## 3. Security findings

| Finding | Status |
|---|---|
| Critical and high dependency advisories (D1) | Fixed; pip-audit, npm audit and Trivy clean |
| SSRF through org-configured URLs, including cloud metadata (D2) | Fixed; validated at save and request time |
| Audit log could be rewritten by the app role (D3) | Fixed in the database: `REVOKE UPDATE` plus a rejecting trigger |
| `LIKE` wildcards in search (D9) | Fixed; values were already bound, so this was over-matching, not injection |
| Demo services and worker metrics bound to all interfaces on a host (D14) | Configurable; documented |
| DNS rebinding between SSRF validation and request (K2) | Open; documented with a mitigation (outbound allow-list) |

Covered by tests: tenant isolation via RLS (including rows without tenant context), cross-org IDs returning 404,
webhook token checks, account lock-out and per-email login rate limiting, injection payloads stored inert, SSRF
targets, secret and PII redaction, LogQL/PromQL selector injection, and prompt-injection evidence flagged
suspicious (also a replay case). Four-eyes approval was verified live in all five integration scenarios: the
proposer got 403 `self_approval`, and the remediation ran only after a second person approved it.

Not done: no external penetration test, no fuzzing, and no test against a real LLM provider (K3). Destructive
security testing against third-party systems was out of scope and was not attempted.

## 4. Performance

Measured on one uvicorn process in a shared 4 vCPU / 16 GB container, with PostgreSQL, Redis and the client on
the same host ([PERFORMANCE.md](PERFORMANCE.md) has the full table and conditions).

- At concurrency 1, reads have p95 under 30 ms; `POST /incidents` has p95 37 ms.
- At concurrency 25, read p95 is 250–600 ms, and `POST /incidents` p95 is 1.36 s.
- Read throughput levels off at about 60–135 req/s per process (K5). There were no errors except deliberate
  429s under the default per-org quota.

Not measured: horizontal scaling, sustained soak, and correlation or AI latency under load. In the integration
run, correlation took 121–925 ms per incident.

## 5. Known issues

AUDIT.md §3 lists K1–K8. In short:
- **K1:** one replay case abstains by design.
- **K2:** DNS rebinding.
- **K3:** no real LLM tested.
- **K4:** Grafana not verified.
- **K5:** single-process throughput.
- **K6:** quiet worker logs.
- **K7:** a slow, uninstrumented dependency (a database) is not named as the cause.
- **K8:** alerts that fire after resolution open a new incident.

## 6. Quality assessment

- **Works end to end on real telemetry.** Five fault types were detected in 75–136 s, each grouped into one
  incident, correlated, diagnosed, remediated with four-eyes approval, resolved and written up.
- **Correctness of root-cause ranking** is good when the fault service produces its own signals or has a recent
  deployment, which was 4 of 5 scenarios. It is weak for shared infrastructure without telemetry (K7).
- **Safety properties held** in every observed case. Remediations never ran without a second approver. The AI
  path reported `disabled` instead of inventing output. Tenancy is enforced by the database.
- **Main remaining risks:** an LLM provider has never been exercised (K3); throughput has been measured on one
  process only; and there has been no production deployment (deployment was out of scope).
