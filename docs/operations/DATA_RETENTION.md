# SENTINEL — Data Retention Policy

## Telemetry (owned by the observability backends)

| Backend | Setting | Default (compose) | Where |
|---|---|---|---|
| Prometheus | `--storage.tsdb.retention.time` | `15d` | `docker-compose.yml` (`PROMETHEUS_RETENTION`) |
| Loki | `limits_config.retention_period` + compactor | `168h` (7 d) | `infra/observability/loki/loki.yaml` |
| Tempo | `compactor.compaction.block_retention` | `72h` (3 d) | `infra/observability/tempo/tempo.yaml` |

Telemetry retention is a platform-wide setting because the backends are shared; per-tenant raw telemetry
retention requires per-tenant backends (documented future work). SENTINEL never copies raw telemetry: evidence
items store *redacted, bounded snapshots* (≤ 20 log lines, ≤ 10 trace summaries, metric statistics).

## SENTINEL data (per organisation, `retention_policies`)

| Data | Default | Min | Max | Purge job |
|---|---|---|---|---|
| Resolved/closed incidents (with timeline, notes, evidence) | 730 d | 30 d | 3650 d | `maintenance.purge_retention` |
| Evidence snapshots of closed incidents (`incident_evidence.data`) | 180 d | 7 d | 3650 d | snapshot body cleared, provenance kept |
| Resolved alerts | 90 d | 7 d | 3650 d | |
| AI requests / analyses | 365 d | 30 d | 3650 d | |
| Audit events | 365 d | 90 d | 3650 d | |
| Service health snapshots | 7 d | 1 d | 90 d | |
| Evaluation runs | 365 d | 30 d | 3650 d | |
| Data exports (files) | 7 d | — | — | file deleted, record kept |

Rules:

- The purge job runs daily (beat), per org, in batches of 1 000 rows, and writes one audit event per category
  with the number of rows removed.
- Incidents that are not resolved/closed are never purged. Postmortems are kept as long as their incident.
- Organisation deletion: an Owner requests deletion (org becomes `pending_deletion`, read-only for non-owners,
  7-day grace period, cancellable). After the grace period the `purge_deleted_orgs` job deletes all tenant rows
  and export files; an audit record of the deletion is retained without content.
- Backups (RDS automated snapshots) retain deleted data until the snapshot expires (default 7 days); this is
  stated in the privacy notice.
