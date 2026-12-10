# SENTINEL — Product Requirements Document

| | |
|---|---|
| Product | SENTINEL — AI-powered SRE & Incident Response Platform |
| Status | v1.0 (implementation baseline) |
| Audience | Engineering, product, security reviewers |

## 1. Problem

Engineering teams that operate several services lose time during incidents because context is fragmented
across log platforms, metric dashboards, tracing tools, deployment history and alerting systems. Diagnosis is
slow, handovers are inconsistent, and post-incident documentation is often reconstructed from memory. An AI
assistant that guesses from incomplete telemetry would make this *worse*: a confident but unsupported root
cause sends responders in the wrong direction.

## 2. Product outcome

One workspace in which an engineer can monitor services, receive alerts, open and run an incident, explore the
related metrics/logs/traces/deployments/dependencies, ask an evidence-grounded AI assistant for help, run
allow-listed diagnostics, request human-approved (simulated or sandbox-only) remediation, and produce a reviewed
postmortem with follow-up tasks — with every step audited.

### Product principles

1. **Evidence first.** Deterministic detection and correlation run before any AI. AI only summarises evidence
   that SENTINEL actually retrieved, and every factual statement cites an evidence ID.
2. **Humans decide.** AI proposes; authorised humans approve. Remediation is simulated or sandbox-only.
3. **Correlation is not causation.** The UI and the AI label observations, hypotheses and recommended checks
   separately, and show confidence and missing information.
4. **Tenant isolation is a product feature.** Every query is scoped to an organisation at the API, service and
   database (row-level security) layers.
5. **Works without AI.** If no LLM provider is configured, every non-AI feature — including deterministic
   correlation and candidate-cause ranking — keeps working.

## 3. Personas

| Persona | Role in SENTINEL | Primary goals |
|---|---|---|
| On-call engineer | Engineer / SRE Engineer | Understand what broke quickly, gather evidence, run safe checks |
| Incident commander | Incident Commander | Coordinate, set severity, assign, approve actions, hand over |
| SRE lead | SRE Engineer / Administrator | Tune alert rules, own reliability, review postmortems, run evaluations |
| Engineering manager | Observer / Administrator | Visibility into incidents, follow-ups, reliability trends |
| Org owner | Owner | Members, roles, integrations, quotas, retention, AI budget, data export/deletion |

## 4. Primary user journeys

### J1 — Monitor
Operator opens the **Overview**: service health (live from Prometheus), open incidents, firing alerts, recent
deployments, AI budget consumption. Drill into a service → golden signals, dependencies, recent deploys,
runbooks, incidents.

### J2 — Detect
The deterministic **detection engine** evaluates alert rules against Prometheus every evaluation interval.
A breach that persists for the rule's `for` duration fires an alert. Alerts are deduplicated by fingerprint and
grouped with related open alerts (same service or dependency-adjacent services within the grouping window).
If the alert policy says so, an incident is created with a deterministic severity. External alerts arrive via
the Alertmanager webhook or the generic alert webhook and follow the same pipeline.

### J3 — Investigate
The engineer opens the **Incident Workspace**. SENTINEL runs a **correlation run**: it gathers metrics, error
logs, log patterns, error/slow traces, dependency health, deployments and alerts for the affected services and
their neighbours within the incident window, ranks and deduplicates them into **evidence items** with
provenance, reconstructs the **timeline**, detects **telemetry gaps** and **contradictions**, and lists
deterministic **candidate causes** (labelled as correlations).

### J4 — Ask the assistant
The engineer asks the **AI assistant** to summarise, propose hypotheses, suggest diagnostics, identify gaps or
draft a handover. The response is a validated structured object: observations (each citing evidence IDs),
hypotheses (with confidence, supporting and contradicting evidence), recommended checks (each an allow-listed
action or a validated telemetry query), missing information, and an explicit abstention when evidence is
insufficient or contradictory.

### J5 — Diagnose and remediate safely
The engineer runs read-only diagnostics from the action catalogue (health inspection, log/trace/metric queries,
deployment and dependency inspection). Results are attached as evidence. Remediation actions (rollback,
restart, scale, feature flag, clear fault) follow *propose → validate → human review → approve → simulated or
sandbox execution → outcome → audit*. The AI can only *propose*; it can never approve or execute.

### J6 — Resolve and learn
The commander resolves the incident with a resolution summary. A **postmortem** is drafted (deterministically
from the record, optionally enriched by AI), edited by humans, reviewed and approved, then published and
exported. Follow-up tasks are tracked with owners and due dates. Runbooks are linked and improved.

### J7 — Administer
Owners/admins manage members, invitations, teams, service ownership, alert and incident policies,
integrations (telemetry backends, webhooks, LLM providers) with encrypted credentials, API keys, quotas, AI
budgets, retention policies, feature flags, audit log search, data export and organisation deletion.

### J8 — Evaluate
An SRE lead runs the **evaluation harness**: versioned scenarios inject real faults into the demo environment
and measure detection time, false positives, context assembly time, evidence precision/recall, timeline
completeness, citation accuracy, unsupported claims, abstention correctness, AI latency and cost. Runs are
stored and compared.

## 5. Functional requirements

| ID | Requirement |
|---|---|
| FR-AUTH-1 | Email/password registration, login, logout, refresh-token rotation, session listing and revocation |
| FR-AUTH-2 | Email verification and password reset via single-use, expiring, hashed tokens |
| FR-AUTH-3 | Account lockout after repeated failed logins; login rate limiting |
| FR-ORG-1 | Create organisations, switch between them, invite members by email with a role |
| FR-ORG-2 | Six roles (Owner, Administrator, Incident Commander, SRE Engineer, Engineer, Observer) with a fixed permission matrix |
| FR-ORG-3 | Teams; services and runbooks can be owned by / restricted to teams |
| FR-ORG-4 | Every mutating operation writes an audit event |
| FR-DEMO-1 | Six instrumented demo services + database + external API simulator, load generator and fault controller |
| FR-DEMO-2 | Nine controllable failure scenarios (latency, errors, DB slowdown, downstream outage, CPU, memory, connection exhaustion, network degradation, bad deployment) plus telemetry faults for evaluation (clock skew, noisy logs, telemetry drop) |
| FR-TEL-1 | Metrics: request rate, error rate, p50/p95/p99 latency, CPU, memory, DB connections, dependency failures, queue depth, availability |
| FR-TEL-2 | Logs: search by time range, service, severity, text, trace ID / request ID; redaction of sensitive fields |
| FR-TEL-3 | Traces: search, trace waterfall with span hierarchy, DB/external spans, error and latency attributes |
| FR-TEL-4 | All telemetry queries are structured, bounded (time range, result count) and tenant-scoped |
| FR-SVC-1 | Service registry with metadata, owner team, tier, health URL, sandbox flag |
| FR-SVC-2 | Trace-derived dependency discovery with history of added/removed edges and per-edge health |
| FR-SVC-3 | Failure propagation analysis and blast-radius estimation; interactive topology graph |
| FR-ALR-1 | Configurable threshold rules on ten signals with `for` duration, comparator, severity and auto-incident flag |
| FR-ALR-2 | Alert ingestion (Alertmanager, generic webhook, manual), fingerprint deduplication, grouping, ack, resolve |
| FR-ALR-3 | Deterministic severity classification (SEV-1..SEV-4) |
| FR-INC-1 | Incident records with all fields in §7 of the brief; per-org human-readable numbers (INC-n) |
| FR-INC-2 | Enforced state machine, assignment, commander, escalation, handover, notes, evidence attachment, related incidents, search/filter |
| FR-COR-1 | Time-window, service, trace/request ID, span, dependency, deployment and alert correlation |
| FR-COR-2 | Error/latency pattern identification, dedup, ranking, provenance, timeline reconstruction |
| FR-COR-3 | Missing-telemetry, contradiction and clock-skew detection |
| FR-AI-1 | Provider-independent LLM adapter (Anthropic, OpenAI-compatible incl. local Ollama/vLLM), timeouts, retries |
| FR-AI-2 | Token budgets, per-tenant monthly budgets, usage and cost tracking |
| FR-AI-3 | Structured, Pydantic-validated responses with validated evidence references and abstention |
| FR-ACT-1 | Action catalogue with JSON-schema parameter validation; read-only diagnostics; simulated/sandbox remediation |
| FR-ACT-2 | Approval workflow with four-eyes rule; execution records; outcomes attached as evidence; audit |
| FR-PM-1 | Postmortem editor, review/approval, export (Markdown/JSON); follow-up tasks with owners and due dates |
| FR-RB-1 | Versioned runbooks, service/incident association, full-text search, team-restricted visibility, AI recommendations with citations |
| FR-EVAL-1 | Versioned scenario dataset, runner, metric calculations, history, comparison, dashboard |
| FR-ADM-1 | API keys, integrations with encrypted secrets, quotas, rate limits, retention policies, feature flags, data export, org deletion, usage dashboard |

## 6. Non-functional requirements

| Category | Requirement |
|---|---|
| Security | Argon2id password hashing; httpOnly + SameSite cookies; CSRF double-submit for cookie auth; hashed API keys and tokens; Fernet-encrypted integration secrets; RLS tenant isolation; least-privilege containers |
| Privacy | Redaction of secrets/PII in telemetry before display to low-privilege roles and *always* before LLM calls |
| Reliability | Telemetry backend calls have timeouts, bounded retries with jitter, and graceful degradation (reported as gaps) |
| Performance | p95 API latency < 300 ms for CRUD; correlation run < 15 s on the demo environment; telemetry queries bounded by quota |
| Scalability | Stateless API; horizontally scalable API and workers; isolated Celery queues; indexed tenant-leading keys; pooled connections |
| Observability | SENTINEL itself emits JSON logs with request IDs, Prometheus metrics (`/metrics`) and OTel traces |
| Auditability | Append-only audit events for security-relevant and incident-relevant actions, including AI suggestions and approvals |
| Cost | AI budgets per org; telemetry retention bounded; AWS footprint documented with teardown |
| Accessibility | Keyboard navigation, focus states, ARIA labels, WCAG AA colour contrast in both themes |
| Maintainability | Modular monolith with explicit module boundaries; typed APIs; migrations; pinned dependencies |

## 7. Out of scope for v1

- Autonomous remediation of real production systems (never).
- Billing/payment processing (data model leaves room for `plan` and quotas).
- SSO/SAML/SCIM (documented as future work; auth module is structured to add an IdP adapter).
- Arbitrary PromQL/LogQL/TraceQL from end users (all queries are structured to enforce tenant scoping).

## 8. Acceptance criteria (product level)

1. Triggering the *downstream API outage* scenario produces a firing alert and an incident without human action.
2. The incident workspace shows correlated error traces ending at the external API span, error logs, the
   dependency edge failure rate, and the deployment timeline.
3. The AI assistant (when configured) cites only evidence IDs that exist in the incident, labels the dependency
   failure as a *hypothesis*, recommends a read-only check, and abstains when evidence is insufficient.
4. A remediation proposed by the AI cannot execute until a different authorised human approves it; the approval
   and outcome are in the audit log and the incident timeline.
5. A postmortem can be generated, edited, approved and exported.
6. A user in organisation A cannot read or modify any organisation B resource through any API.
