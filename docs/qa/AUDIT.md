# Implementation audit and defect report (Phase 16)

Audit date: 2026-12-10. Scope: the `archive/sentinel-platform` branch — backend, frontend, demo services,
migrations, workers, CI, Docker/Terraform configuration and documentation. Every finding below was
reproduced. Every fix was verified by a test that fails without the fix and passes with it, unless noted.

Severity: **Critical** (exploitable or data-corrupting), **High** (security weakness or broken core flow),
**Medium** (wrong behaviour users hit), **Low** (minor correctness or hygiene).

## 1. Defects found and fixed

| # | Sev | Area | Defect | Fix and evidence |
|---|---|---|---|---|
| D1 | Critical | Dependencies | `pyjwt 2.10.1` had published key-substitution and authentication-bypass advisories (CVE-2026-102268 and others). `cryptography 44`, `starlette 0.41` (through FastAPI 0.115), `python-multipart 0.0.20` and `opentelemetry 1.29` also had advisories. Found by Trivy and pip-audit in CI. | Upgraded to pyjwt 2.15.1, cryptography 51.0.1, FastAPI 0.166/Starlette 1.10, python-multipart 0.0.34 and OpenTelemetry 1.46.1, in the backend and the demo services. pip-audit and Trivy are clean and all tests pass (commit `c588551`). |
| D2 | High | SSRF | Org-supplied integration URLs (Prometheus, Loki, Tempo, Grafana, sandbox controller, LLM base URL) were not validated. An org admin could make the server call cloud metadata endpoints. | Validated at save time and again before each request, including DNS resolution. Metadata, link-local, multicast and reserved targets are blocked. `tests/unit/test_ssrf.py` (17 tests) and `tests/integration/test_security.py` cover it (commit `30ee742`). |
| D3 | High | Audit integrity | The application database role had `UPDATE` on `audit_events`, so a compromised app could rewrite history. | Migration `0003`: `REVOKE UPDATE` plus a `BEFORE UPDATE` trigger that rejects every role. Upgrade and downgrade verified, and an integration test covers it (commit `803ed2b`). |
| D4 | High | CI | The CI pipeline had never passed: pytest could not import `app`, the Trivy action tag did not exist, `npm audit` flagged dev-tooling advisories, and pip-audit crashed on the runner. | Fixed the pytest path, pinned trivy-action `v0.36.0`, bumped Playwright to 1.63, overrode postcss, moved to Tailwind 4.3.5 (dropping `tar`), and made pip-audit audit the pinned export. CI is green as of `af16842`. |
| D5 | Medium | Org creation | Two users creating organisations with the same name at the same moment collided on the generated slug. The slower one got "Telemetry tenant is already assigned" or a 500, with no way to fix it. Found by the parallel Playwright sweep. | Generated slugs skip candidates whose slug or derived tenant is taken, and retry inside a savepoint on unique violations. `test_org_creation.py`: 2 of 3 tests fail on the old code (commit `a6b9be1`). |
| D6 | Medium | Demo seed | `seed-demo` registered `http://<svc>:8000/healthz`, but the demo services serve `/health`, so every diagnostic health check on the demo tenant returned 404. | Corrected the path. `test_seed_demo.py` checks idempotency and that each seeded URL matches a real route (commit `f3f5ab0`). |
| D7 | Medium | Frontend layout | On a 390 px phone, Alert rules rendered 884 px wide and Members 603 px. An `sr-only` table header (absolutely positioned) escaped its scroll container. | The table wrapper is now positioned. `e2e/layout-a11y.spec.ts` asserts no horizontal scroll on all 20 pages at three widths (commit `a6eb232`). |
| D8 | Medium | Accessibility | Light-theme status badges measured 3.85–4.39:1 contrast (WCAG AA requires 4.5:1). A scrollable table region could not be reached by keyboard. | Darkened the info, warning, success and danger tokens (all now ≥ 4.79:1 on their tints). The table region is focusable and labelled. axe reports no serious or critical violations on any page in either theme. |
| D9 | Low | Search | Incident, alert, service and audit searches put user text into `ILIKE` unescaped, so `%` or `_` widened the match (`q=%%%` returned every row). Not injection, because values were bound. | Shared `contains_pattern` helper with an `ESCAPE` clause. `test_search_wildcards.py` fails without the fix (commit `af0ba08`). |
| D10 | Low | Demo | OpenTelemetry 1.46 moved `LoggingHandler` out of the SDK, so the demo services failed to import after D1. | Imported from `opentelemetry-instrumentation-logging` (pinned). Import, ruff and an in-process request check pass. |
| D11 | High | Detection | Found by the Phase 19 integration run. A dependency failure (partner-api down) raised alerts on partner-api's callers, which were split across two incidents. Rules were evaluated in service-creation order, so a caller could open an incident before the service it depends on had one to join. | Firing signals are ingested deepest-dependency first, so the cascade groups into one incident. `test_cascade_groups_into_one_incident_regardless_of_evaluation_order` fails on the old code (commit `aac332b`). |
| D12 | Medium | Correlation | Found in the same run. When two candidate causes scored equally, ties were broken alphabetically, so a caller (order-service) could rank above the dependency actually failing (partner-api). | Equal scores now rank the deeper callee first. Two unit tests cover tie-breaking and cycles in the call graph (commit `aac332b`). |
| D13 | High | Background jobs | Found in the same run. A correlation run stayed `queued` forever. SQLAlchemy fires `after_commit` when a SAVEPOINT is released, and alert ingest uses one savepoint per alert, so the correlation task (and any other post-commit job) could be enqueued before the outer transaction committed. A worker that read first found no run and silently skipped it. | Post-commit hooks now fire only when the outermost transaction commits. `test_after_commit.py` fails on the old code (commit `9b9c7ce`). |
| D14 | Low | Network exposure | The demo services and the Celery worker metrics server always listened on `0.0.0.0`, which is right in a container and wrong on a host. | `HOST` and `SENTINEL_WORKER_METRICS_ADDR` are now configurable; the integration run used `127.0.0.1` (commit `d778e83`). |
| D15 | High | Correlation | Found in the integration run (`elevated_error_rate`). Every deployment in the 30-minute window before onset added +0.25, so a bad deploy, its rollback and a re-deploy of payment-service scored 0.75. The guard meant to keep a symptom-free deploy out of the candidates never fired, because the deploy's own reference counted as support. payment-service, with no symptoms, ranked above the faulty order-service. | One deployment bonus per service; a deployed service needs a symptom of its own (anomalous metric, failing calls, culprit traces or error logs) to be a candidate. A new unit test fails on the old code; replay evaluation unchanged at 15/16 (commit `41fe178`). |
| D16 | Low | Frontend | Found while capturing screenshots of the integration run. The correlation tab ran a candidate's rationale sentences together ("partner-apiculprit span…"): the API returns a list, the console typed it as a string. | Rendered as a list (commit `87e3fd9`). |

## 2. Areas audited with no defect found

| Area | What was checked | Result |
|---|---|---|
| Models vs migrations | `alembic check` against a fresh database after `upgrade head` | No drift |
| API contract | Exported OpenAPI vs the committed `frontend/openapi.json` and generated types (CI drift gate) | Identical. The FastAPI upgrade only added the `input`/`ctx` fields of `ValidationError` |
| Tenant isolation | RLS enabled and forced on 38 tenant tables. Cross-tenant ids return 404 (`test_foreign_ids_and_orgs_are_not_found`). Playwright `tenancy.spec.ts` | Holds. `memberships`/`invitations` are deliberately exempt (identity resolution before a tenant is bound), now documented in `SECURITY_MODEL.md` |
| Auth | Lockout after 10 failures, per-email and per-IP login limits, CSRF double-submit, webhook tokens (missing, wrong or cross-integration → 401) | Covered by integration tests, all passing |
| Workers | Every beat entry is a registered task; every task routes to a queue that a compose worker consumes; remediation execution is not `acks_late` | `tests/unit/test_workers.py` |
| Debug code | `TODO`, `FIXME`, `breakpoint()`, `pdb`, `console.log`, stray `print` in app code | None found |
| Env configuration | `scripts/check_env_docs.py` (every setting documented in `.env.example` and `ENVIRONMENT.md`) | Passes in CI |
| SAST | `bandit -ll` | 0 issues |
| Secrets in repository | gitleaks in CI over the full history, plus a manual scan of each diff before pushing | Clean. Only documented local-development placeholders (`*-change-me`) exist |

## 3. Known issues and limitations (not fixed)

| # | Item | Why it stays |
|---|---|---|
| K1 | Replay evaluation passes 15/16. In `user-memory` the engine ranks the right cause first, then abstains because the only support is metrics, while the dataset expects a committed answer. | The abstention follows the project rule "abstain when evidence is insufficient". Loosening it to pass one case would trade safety for score. The CI gate (≥ 0.9) passes. |
| K2 | DNS-rebinding gap in the SSRF check: validation and the request resolve the name separately. | Documented in `SECURITY_MODEL.md` §4a. Mitigation is `SENTINEL_OUTBOUND_ALLOWED_HOSTS`. |
| K3 | Real LLM providers have not been exercised end to end. | No provider key is available to this project. Without one, the AI path is tested in its `provider: none` state and with the deterministic test provider. |
| K4 | Grafana is not verified. | Its official download host returned 403 from this environment. Grafana is optional (dashboards only). |
| K5 | Single-process API throughput levels off at about 60–135 req/s for database reads (`docs/qa/PERFORMANCE.md`). | Expected for one Python process. Horizontal scaling was not measured. |
| K6 | Celery workers do not log per-task completion lines at `INFO` in this configuration, which makes local debugging harder. | Made D13 harder to diagnose: the stuck run left no log line. Task outcomes are visible through task state in the database. |
| K7 | A dependency that becomes slow without failing is not blamed through its callers. In the `database_slowdown` integration scenario all four database clients were delayed by 900 ms; correlation ranked one of them (inventory-service) first and did not name `demo-db`, which is registered but not instrumented. The engine only reads a per-target signal for dependency error rate, not dependency latency. | Adding a dependency-latency signal (for example, from client spans or a `dependency_latency` metric) is a feature, not a fix, and was left out of this QA pass. The incident itself (detection, grouping, diagnostics, remediation) worked. |
| K8 | Alerts that keep firing after an incident is resolved (for example, Prometheus rules with a `for` window that lags the fix) open a new incident instead of re-attaching to the one just resolved. Seen six times in the integration runs. | A cooldown that re-attaches to a recently resolved incident would be an improvement. Not changed in this pass: it alters grouping semantics and needs a product decision. |

See [`QA_REPORT.md`](QA_REPORT.md) for the overall results and [`INTEGRATION.md`](INTEGRATION.md) for the integration run.
