# SENTINEL — Implementation Roadmap

All phases are implemented. Current status, verification evidence and known limitations are in
[HANDOVER.md](HANDOVER.md).

| Phase | Scope | Exit gate |
|---|---|---|
| 0 | Requirements, architecture, data model, API, security, AI safety, retention | Docs in `docs/` |
| 1 | Repo, backend/frontend foundations, Compose stack (Postgres, Redis, Prometheus, Grafana, Loki, Tempo, Collector, Alertmanager, Mailpit), config, logging, health, CI | `docker compose up` brings up healthy infra + API |
| 2 | Auth, sessions, email verification, reset, orgs, invitations, teams, RBAC, audit, RLS | Tenant-scoped API with role checks |
| 3 | Demo microservices, fault injection, load generator | Faults visibly change telemetry |
| 4 | Telemetry adapters, query specs, explorers APIs, Grafana dashboards, retention config | Metrics/logs/traces queryable through SENTINEL |
| 5 | Service registry, trace-derived dependency discovery, history, blast radius, topology | Topology graph from real traces |
| 6 | Alert rules, detection engine, ingestion webhooks, dedup, grouping, severity, incident creation | Fault → alert → incident without humans |
| 7 | Incident lifecycle, timeline, notes, handovers, evidence, related incidents, workspace | Full incident workflow |
| 8 | Correlation engine, ranking, gaps, contradictions, candidate causes | Evidence pack with provenance |
| 9 | LLM adapters, prompts, validation, budgets, usage | Cited, validated, abstaining AI output |
| 10 | Action catalogue, approvals, simulated/sandbox execution | Four-eyes remediation workflow |
| 11 | Postmortems, follow-ups, runbooks | Approved, exported postmortem |
| 12 | Evaluation dataset, runner, metrics, dashboard | Stored, comparable evaluation runs |
| 13 | API keys, integrations, quotas, rate limits, retention jobs, export, deletion, feature flags, usage | SaaS governance |
| 14 | Frontend integration and polish across 20 screens | No dead controls |
| 15 | Documentation, Terraform, production Dockerfiles, CI/CD, handover | Handover report |
