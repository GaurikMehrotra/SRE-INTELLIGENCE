# SENTINEL — Integration Strategy

Integrations are org-scoped records (`integrations` table) with a `kind`, non-secret `config` (JSON) and
encrypted `secret`. Every integration has a `test` operation that performs a real call and records
`status`, `last_check_at` and `last_error`. An integration that is not configured is shown as *not configured*
— never as operational.

| Kind | Direction | Purpose | Config | Secret |
|---|---|---|---|---|
| `prometheus` | outbound | Metrics queries for detection, explorers, correlation | `base_url`, `tenant_label` | optional basic auth / bearer |
| `loki` | outbound | Log queries | `base_url` | optional |
| `tempo` | outbound | Trace search and retrieval | `base_url` | optional |
| `alertmanager_webhook` | inbound | Alert ingestion from Prometheus Alertmanager | — | webhook token (hashed) |
| `alert_webhook` | inbound | Generic JSON alerts from any tool | — | webhook token |
| `deployment_webhook` | inbound | Deployment/change events from CI/CD | — | webhook token |
| `llm` | outbound | AI provider (`anthropic`, `openai`, `openai_compatible` incl. Ollama/vLLM) | `provider`, `model`, `base_url`, `max_output_tokens`, `price_per_1k_input/output` | API key |
| `sandbox_controller` | outbound | Sandbox remediation + fault control of the demo environment | `base_url` | optional bearer |
| `grafana` | link-out | Deep links from SENTINEL to Grafana dashboards | `base_url` | — |

Resolution order for telemetry and LLM: org integration (if enabled) → platform default from environment
variables (`SENTINEL_PROMETHEUS_URL`, …, `SENTINEL_LLM_*`) when `SENTINEL_ALLOW_PLATFORM_DEFAULTS=true`
(on for local/demo, off for multi-tenant SaaS). The tenant selector value is the org's `telemetry_tenant`
(defaults to the slug, changeable only via the platform CLI), so a tenant can never point its selector at
another tenant's telemetry.

Adapter interfaces live in `app/modules/telemetry/adapters/*` and `app/modules/ai/providers/*`; new vendors
(Datadog, CloudWatch, Elastic, PagerDuty, GitHub deployments API) are added by implementing the same protocol.
