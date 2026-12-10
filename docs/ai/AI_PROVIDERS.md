# AI provider configuration and failure handling

SENTINEL works without an LLM. Detection, severity, correlation, candidate-cause ranking, the evidence
pack, action approval and the deterministic postmortem draft are all plain Python. The LLM only *explains* an
evidence pack that has already been assembled. Its output is validated, and it is never allowed to execute
anything. [AI_SAFETY.md](AI_SAFETY.md) covers the safety design. This page covers configuration and operations.

## 1. Choosing a provider

Configuration is resolved **per organisation**, in this order (`app/modules/ai/providers/registry.py`):

1. The organisation's own enabled **LLM integration** (Integrations → *LLM provider*). Its API key is stored
   Fernet-encrypted.
2. The **platform default** from `SENTINEL_LLM_*`, if `SENTINEL_ALLOW_PLATFORM_DEFAULTS=true` and the provider is
   not `none`.
3. Otherwise **disabled**.

| Provider | `SENTINEL_LLM_PROVIDER` | Required | Endpoint called |
|---|---|---|---|
| Anthropic | `anthropic` | `SENTINEL_LLM_API_KEY`, `SENTINEL_LLM_MODEL` | `{base_url or https://api.anthropic.com}/v1/messages` |
| OpenAI | `openai` | `SENTINEL_LLM_API_KEY`, `SENTINEL_LLM_MODEL` | `{base_url or https://api.openai.com/v1}/chat/completions` (JSON mode) |
| OpenAI-compatible (Ollama, vLLM, LM Studio, gateways) | `openai_compatible` | `SENTINEL_LLM_BASE_URL`, `SENTINEL_LLM_MODEL`; key optional | `{base_url}/chat/completions` |
| None | `none` | — | — |

Example for local Ollama with Docker Compose (the host is reachable from containers as `host.docker.internal`):

```bash
SENTINEL_LLM_PROVIDER=openai_compatible
SENTINEL_LLM_BASE_URL=http://host.docker.internal:11434/v1
SENTINEL_LLM_MODEL=llama3.1:8b
```

On Linux, this also needs `extra_hosts: ["host.docker.internal:host-gateway"]` on the `worker-ai` service. Small
local models often fail schema validation; such analyses are recorded as `failed` with `schema_invalid`.

Set `SENTINEL_LLM_PRICE_PER_1K_INPUT_USD` and `SENTINEL_LLM_PRICE_PER_1K_OUTPUT_USD` to your model's real prices.
They drive the cost figures on the Usage page and the per-organisation USD budget. The defaults are only
placeholders.

If `SENTINEL_OUTBOUND_ALLOWED_HOSTS` is set, the provider's host must be in it. Organisation-supplied base URLs are
validated against SSRF: link-local and metadata addresses are always refused.

## 2. Request lifecycle

1. `POST …/incidents/{id}/ai/analyses`. The API checks the permission and the per-user AI rate limit
   (`SENTINEL_RATE_LIMIT_AI_PER_USER`/min), creates an `ai_analyses` row with status `pending`, and enqueues
   `sentinel.ai.run_analysis` on the **`ai`** queue (the `worker-ai` service).
2. The worker builds the evidence pack. Items are dropped to fit `SENTINEL_LLM_MAX_INPUT_CHARS`, and each drop is
   recorded as an `evidence_truncated` issue.
3. The budget check runs *before* any provider call: monthly token and USD budgets (Settings → Quotas) and the
   output-token cap.
4. One provider call, with transport retries. If the response does not parse into the required schema, **one**
   repair attempt is made.
5. Deterministic validation runs: every claim must cite evidence IDs that exist in the pack, abstention rules are
   applied, and unsafe or unknown action suggestions are dropped.
6. The `ai_requests` row records the provider, model, tokens, estimated cost, latency, attempts and status.

The UI polls the analysis until it leaves `pending` or `running`.

## 3. Statuses and what to do about them

| Analysis status | Meaning | Operator action |
|---|---|---|
| `completed` | Validated output with citations. | — |
| `abstained` | The model, or the validator, judged the evidence insufficient. The output lists the gaps. | Expected behaviour. Collect the missing evidence (logs, traces, deployments) and run again. |
| `disabled` | No provider resolved for this organisation. | Configure an LLM integration or the platform default. |
| `refused` / `budget_exceeded` | The token or USD budget would be exceeded. | Raise the quota in Settings → Quotas, or wait for the next month. |
| `failed` + `provider_error` | Timeout, network error, 4xx (bad key or model) or 5xx after retries. The error text is stored on the request. | Check the key, model, base URL and outbound allow-list; see the `worker-ai` logs. |
| `failed` + `invalid_output` | The response still violated the schema after the repair attempt. | Use a stronger model; check the `schema_invalid` issue detail. |
| `failed` + `error` | Unexpected exception (logged with the analysis id). | Investigate the `worker-ai` logs. |
| stuck in `pending` | No `ai` queue consumer is running. | `docker compose ps worker-ai`; tasks stay in Redis until a worker starts. |

Retries: up to `SENTINEL_LLM_MAX_RETRIES` (default 2) on timeouts, transport errors and HTTP 429/500/502/503/504,
with exponential backoff and jitter (capped at 4 s). Calls time out after `SENTINEL_LLM_TIMEOUT_SECONDS`.

## 4. Observability

- Prometheus metrics: `sentinel_ai_requests_total{provider,status}` and `sentinel_ai_tokens_total{provider,direction}`.
- Usage page (`/o/{org}/usage`) and `GET …/usage`: monthly tokens and cost against the budget.
- Every analysis shows the provider, model, latency, token counts, validation issues and the evidence it cited.
- Users give feedback (helpful / not helpful). Evaluation runs (`/o/{org}/evaluation`) measure abstention
  correctness, evidence precision and recall, and root-cause hit rate.

## 5. Data sent to the provider

Only the evidence pack goes out: incident metadata, alert and metric summaries, redacted log excerpts, trace
summaries, deployments, topology facts and similar incidents, plus the fixed system prompt. Secrets and tokens
are redacted before packing (`app/core/redaction.py`). User passwords, API keys and integration secrets are
never included. If data must not leave your network, use `openai_compatible` with a self-hosted model.
