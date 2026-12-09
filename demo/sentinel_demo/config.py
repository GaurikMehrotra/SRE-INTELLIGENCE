from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class DemoConfig:
    service: str = field(default_factory=lambda: os.environ.get("SERVICE_NAME", "api-gateway"))
    version: str = field(default_factory=lambda: os.environ.get("SERVICE_VERSION", "1.0.0"))
    tenant: str = field(default_factory=lambda: os.environ.get("SENTINEL_TENANT", "demo"))
    environment: str = field(default_factory=lambda: os.environ.get("DEPLOYMENT_ENVIRONMENT", "demo"))
    otlp_endpoint: str = field(default_factory=lambda: os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", ""))
    db_dsn: str = field(default_factory=lambda: os.environ.get("DEMO_DB_DSN", "postgresql://demo:demo@localhost:5432/shop"))
    redis_url: str = field(default_factory=lambda: os.environ.get("DEMO_REDIS_URL", "redis://localhost:6379/0"))
    chaos_token: str = field(default_factory=lambda: os.environ.get("CHAOS_TOKEN", ""))
    memory_limit_bytes: int = field(default_factory=lambda: int(os.environ.get("MEMORY_LIMIT_BYTES", str(256 * 1024 * 1024))))
    db_pool_max: int = field(default_factory=lambda: int(os.environ.get("DB_POOL_MAX", "10")))
    http_timeout: float = field(default_factory=lambda: float(os.environ.get("HTTP_TIMEOUT_SECONDS", "3.0")))

    def url_for(self, target: str) -> str:
        env_key = target.upper().replace("-", "_") + "_URL"
        return os.environ.get(env_key, f"http://{target}:8000")


CONFIG = DemoConfig()

# Which services use which dependencies (also documents the demo topology).
USES_DB = {"user-service", "order-service", "payment-service", "inventory-service"}
USES_QUEUE = {"order-service", "notification-service"}
