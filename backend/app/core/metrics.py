"""Prometheus metrics for SENTINEL's own engines (API process and Celery workers).

Workers run with ``PROMETHEUS_MULTIPROC_DIR`` set; their main process serves the aggregated registry on
port 9100 (see ``app.workers.runtime``).
"""

from prometheus_client import Counter, Histogram

DETECTION_EVALUATIONS = Counter("sentinel_detection_evaluations_total", "Alert rule evaluations", ["outcome"])
ALERTS_INGESTED = Counter("sentinel_alerts_ingested_total", "Alerts ingested", ["source", "result"])
INCIDENTS_CREATED = Counter("sentinel_incidents_created_total", "Incidents created", ["source"])
CORRELATION_DURATION = Histogram(
    "sentinel_correlation_duration_seconds",
    "Correlation run duration",
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 80),
)
TELEMETRY_QUERIES = Counter(
    "sentinel_telemetry_queries_total", "Telemetry backend queries", ["backend", "outcome"]
)
AI_REQUESTS = Counter("sentinel_ai_requests_total", "LLM requests", ["provider", "status"])
AI_TOKENS = Counter("sentinel_ai_tokens_total", "LLM tokens", ["provider", "direction"])
ACTIONS_EXECUTED = Counter("sentinel_actions_executed_total", "Actions executed", ["action_type", "outcome"])
