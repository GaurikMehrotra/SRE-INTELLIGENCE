# SENTINEL: project overview, demo script and talking points

This page is for walking someone through the project: what it is, how to demo it in about ten minutes, and the
engineering decisions and defects worth discussing. Every number here comes from a recorded run in
[`docs/qa/`](qa/); nothing is projected.

## One-paragraph summary

SENTINEL is a multi-tenant incident-response platform for SRE teams. Deterministic rules detect problems in
metrics, logs and traces. A correlation engine assembles an evidence pack (anomalous metrics, error logs, failing
traces, recent deployments, dependency paths) and ranks candidate causes, recording gaps and contradictions. An
optional LLM explains that evidence, must cite it, and abstains when it is thin; it never executes anything.
Remediation comes from a closed catalogue, needs a second person's approval, and only touches sandbox services.

## Design decisions worth discussing

| Decision | Why | Trade-off |
|---|---|---|
| Rules and correlation are deterministic; the LLM only explains | Detection and ranking must be reproducible and testable without a model; the replay evaluation gates CI | Less "magic"; the engine misses causes that no rule or signal captures |
| Citations validated, abstention built in | An unsupported claim during an outage costs more than no claim | Answers are sometimes "insufficient evidence" (see replay case `user-memory`, `AUDIT.md` K1) |
| Four-eyes approval, closed action catalogue, sandbox mode | Automation that can restart or roll back production is the riskiest part of an SRE tool | Slower remediation; no free-form commands |
| Modular monolith (FastAPI) + Celery queues per concern | One deployable and one database for a small team, with module boundaries kept in code | Single-process API throughput levels off at about 60–135 req/s for reads (`PERFORMANCE.md`); scale-out is horizontal |
| PostgreSQL row-level security for tenancy | Isolation holds even if an application query forgets its org filter | Every session must set tenant context; identity tables need a narrow, documented exemption |
| Append-only audit log enforced in the database | A compromised app role cannot rewrite history | Corrections are new events, never edits |
| Outbound URL validation (SSRF) at save time and request time | Org admins configure Prometheus/Loki/LLM URLs | DNS rebinding remains a documented gap; mitigated by an allow-list setting |

## Defects found by testing (good interview stories)

These came out of the QA phases, each with a regression test that fails on the old code. Full list:
[`docs/qa/AUDIT.md`](qa/AUDIT.md).

- **A dependency outage split into two incidents (D11).** Against a real Prometheus/Alertmanager stack, an outage
  of `partner-api` raised alerts on its callers. Rules ran in service-creation order, so a caller sometimes opened
  an incident before the failing dependency had one to join. Fix: ingest firing signals deepest-dependency
  first.
- **Ties broken alphabetically (D12).** With equal scores, `order-service` outranked `partner-api` purely by name.
  Fix: on ties, the deeper callee ranks first.
- **A correlation run stuck in `queued` forever (D13).** SQLAlchemy fires `after_commit` when a SAVEPOINT is
  released, not only on the real commit. Alert ingest uses a savepoint per alert, so the correlation task could
  be queued before its row was committed, and a fast worker skipped it. Fix: post-commit hooks wait for the
  outermost commit. It only showed up under real timing, which is why the integration run matters.
- **Concurrent sign-ups colliding on an org slug (D5)**, found by running the Playwright suite in parallel.
- **Vulnerable dependencies (D1)**, including a critical PyJWT advisory, caught by Trivy and pip-audit in CI.

## Ten-minute demo script

Prerequisites: the README quick start (`cp .env.example .env`, `docker compose up -d --build`). The `migrate`
service seeds the demo organisation. Sign in at http://localhost:3000 as the demo admin.

1. **Overview** (1 min). Service health, open incidents, recent deployments. Point out that the seven demo
   services are real processes emitting OpenTelemetry metrics, logs and traces.
2. **Inject a fault** (1 min). Start the `downstream_api_outage` scenario on the chaos controller, the same
   way as the README's `elevated_error_rate` example. It takes partner-api down.
3. **Detection** (2 min). Within about two minutes, alerts fire on payment-, order- and api-gateway services and
   group into **one** incident. Show severity reasons (tier and blast radius).
4. **Correlation** (2 min). Open the incident's correlation tab: the evidence pack by kind, the ranked candidates
   with partner-api first, and the recorded gaps (for example, truncated logs).
5. **AI panel** (1 min). With no provider configured it reports `disabled`. With one, it summarises only the
   cited evidence and abstains when the evidence is thin.
6. **Remediation with four eyes** (2 min). Propose `clear_fault` on partner-api. Show that the proposer cannot
   approve it. A second user with the incident-commander role (invite one beforehand) approves, and the action
   runs against the sandbox.
7. **Close out** (1 min). Move the incident to resolved and generate the postmortem draft, whose timeline is
   built from the recorded events.

## What is not done

See [`docs/qa/AUDIT.md`](qa/AUDIT.md) §3 and [`docs/HANDOVER.md`](HANDOVER.md). In short: no real LLM provider has
been exercised end to end; Grafana dashboards were not verified; throughput was measured on one process only; and
nothing has been deployed (deployment was out of scope).
