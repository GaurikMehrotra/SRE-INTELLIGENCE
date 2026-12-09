# SENTINEL — Data Model

All primary keys are UUIDv4; all timestamps are `timestamptz` (UTC). Tenant tables carry `org_id` and are
protected by row-level security (see `SECURITY_MODEL.md`). The SQLAlchemy models in `backend/app/modules/*/models.py`
and the Alembic migrations in `backend/alembic/versions` are the source of truth; this document is the map.

## ERD — identity & tenancy

```mermaid
erDiagram
  users ||--o{ user_sessions : has
  users ||--o{ auth_tokens : has
  users ||--o{ memberships : has
  organizations ||--o{ memberships : has
  organizations ||--o{ invitations : has
  organizations ||--o{ teams : has
  teams ||--o{ team_members : has
  users ||--o{ team_members : in
  organizations ||--|| org_quotas : has
  organizations ||--|| retention_policies : has
  organizations ||--o{ api_keys : has
  organizations ||--o{ integrations : has
  organizations ||--o{ org_feature_flags : overrides
  feature_flags ||--o{ org_feature_flags : default
  organizations ||--o{ audit_events : logs
  organizations ||--o{ data_exports : has
  organizations ||--o{ notifications : has
  users { uuid id PK; citext email UK; text password_hash; text full_name; timestamptz email_verified_at; int failed_login_count; timestamptz locked_until }
  organizations { uuid id PK; text name; text slug UK; text plan; text status; jsonb settings; timestamptz deletion_requested_at }
  memberships { uuid id PK; uuid org_id FK; uuid user_id FK; text role }
  invitations { uuid id PK; uuid org_id FK; citext email; text role; text token_hash; timestamptz expires_at; timestamptz accepted_at }
  api_keys { uuid id PK; uuid org_id FK; text prefix; text key_hash; text role; timestamptz expires_at; timestamptz revoked_at }
  integrations { uuid id PK; uuid org_id FK; text kind; jsonb config; bytea secret_encrypted; text webhook_token_hash; bool enabled }
  audit_events { uuid id PK; uuid org_id; text actor_type; uuid actor_id; text action; text resource_type; text resource_id; jsonb metadata }
```

## ERD — services, telemetry metadata, alerts, incidents

```mermaid
erDiagram
  services ||--o{ service_dependencies : source
  services ||--o{ service_dependencies : target
  services ||--o{ dependency_changes : involves
  services ||--o{ service_health_snapshots : has
  services ||--o{ deployments : has
  teams ||--o{ services : owns
  alert_rules ||--o{ alert_rule_states : tracks
  alert_rules ||--o{ alerts : fires
  services ||--o{ alerts : about
  incidents ||--o{ alerts : groups
  incidents ||--o{ incident_services : affects
  services ||--o{ incident_services : in
  incidents ||--o{ incident_events : timeline
  incidents ||--o{ incident_notes : has
  incidents ||--o{ incident_evidence : has
  incidents ||--o{ correlation_runs : has
  incidents ||--o{ incident_links : related
  services { uuid id PK; uuid org_id; text name; text kind; int tier; uuid team_id; text health_url; bool is_sandbox; text status }
  service_dependencies { uuid id PK; uuid source_service_id; uuid target_service_id; text protocol; text discovered_from; float error_rate; float p95_ms; bool is_active }
  deployments { uuid id PK; uuid service_id; text version; text previous_version; text status; text source; timestamptz started_at }
  alert_rules { uuid id PK; text signal; text comparator; float threshold; int for_seconds; text severity; bool auto_create_incident }
  alerts { uuid id PK; text fingerprint; text source; text status; text severity; int occurrence_count; uuid incident_id; text group_key }
  incidents { uuid id PK; int number; text title; text severity; text status; uuid owner_id; uuid commander_id; timestamptz started_at; timestamptz detected_at }
  incident_evidence { uuid id PK; text ref; text kind; text source; jsonb query; jsonb data; float score; text fingerprint; bool pinned }
  correlation_runs { uuid id PK; text status; jsonb gaps; jsonb contradictions; jsonb candidate_causes; int duration_ms }
```

## ERD — AI, actions, knowledge, evaluation

```mermaid
erDiagram
  incidents ||--o{ ai_requests : costs
  incidents ||--o{ ai_analyses : has
  ai_requests ||--o| ai_analyses : produces
  incidents ||--o{ action_requests : has
  ai_analyses ||--o{ action_requests : proposes
  incidents ||--o| postmortems : has
  postmortems ||--o{ postmortem_reviews : has
  postmortems ||--o{ follow_up_tasks : has
  incidents ||--o{ follow_up_tasks : has
  runbooks ||--o{ runbook_versions : versions
  runbooks ||--o{ runbook_services : covers
  runbooks ||--o{ incident_runbooks : linked
  evaluation_runs ||--o{ evaluation_results : has
  ai_requests { uuid id PK; text purpose; text provider; text model; text status; int input_tokens; int output_tokens; numeric cost_usd; int latency_ms }
  ai_analyses { uuid id PK; text purpose; jsonb output; text[] evidence_refs; bool abstained; text feedback }
  action_requests { uuid id PK; text action_type; text category; text mode; jsonb params; text status; text proposed_by_type; uuid approved_by; jsonb result }
  postmortems { uuid id PK; text status; jsonb timeline; jsonb root_cause_hypotheses; text confirmed_cause; bool ai_generated; uuid approved_by }
  follow_up_tasks { uuid id PK; text title; uuid owner_id; date due_date; text priority; text status }
  runbooks { uuid id PK; text title; text content; int current_version; uuid[] visibility_team_ids; tsvector search_vector }
  evaluation_runs { uuid id PK; text dataset_version; text status; jsonb summary }
  evaluation_results { uuid id PK; text scenario_id; text status; jsonb metrics }
```

## Table notes

| Table | Notes |
|---|---|
| `org_counters` | Per-org sequences (`incident_number`, `evidence_ref`) incremented with `SELECT … FOR UPDATE` |
| `alerts` | Partial unique index `(org_id, fingerprint) WHERE status <> 'resolved'` guarantees one open alert per fingerprint |
| `alert_rule_states` | One row per (rule, service); deterministic `ok → pending → firing → ok` state machine |
| `incident_events` | Append-only timeline; `occurred_at` (event time) is distinct from `recorded_at` (ingest time) to expose clock skew |
| `incident_evidence` | `ref` is a per-incident stable citation ID (`EV-12`). `query` stores provenance (backend, query, range); `data` holds a *redacted* snapshot; `fingerprint` dedups |
| `correlation_runs` | Each investigation is reproducible: window, services considered, gaps, contradictions, candidate causes and timings are stored |
| `ai_requests` | Every LLM call (including failed, rejected and budget-blocked ones) is recorded for cost and audit |
| `action_requests` | Full lifecycle of diagnostics and remediation; four-eyes enforced in the service layer |
| `runbooks.search_vector` | Generated `tsvector` column with GIN index for full-text search |
| `service_health_snapshots` | Periodic health samples for history sparklines; short retention |

## Indexing strategy

- Every tenant table: index leading with `org_id`, followed by the main filter/sort column
  (e.g. `incidents(org_id, status, started_at desc)`, `alerts(org_id, status, last_seen_at desc)`,
  `audit_events(org_id, created_at desc)`, `incident_events(incident_id, occurred_at)`).
- Unique constraints are tenant-scoped (`services(org_id, name)`, `incidents(org_id, number)`).
- GIN on `runbooks.search_vector`; trigram is a documented future addition for fuzzy service search.
