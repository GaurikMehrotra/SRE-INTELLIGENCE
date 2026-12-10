"""Application configuration loaded from environment variables (prefix ``SENTINEL_``)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SENTINEL_", env_file=".env", extra="ignore")

    # --- runtime -----------------------------------------------------------------------------------
    env: Literal["development", "test", "staging", "production"] = "development"
    service_name: str = "sentinel-api"
    version: str = "1.0.0"
    log_level: str = "INFO"
    log_json: bool = True
    expose_api_docs: bool = True
    frontend_url: str = "http://localhost:3000"
    public_api_url: str | None = None  # base for webhook URLs; defaults to frontend_url (it proxies /api)
    # NoDecode: read as comma-separated text (split by _split_csv) instead of JSON.
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- database / redis --------------------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://sentinel_app:sentinel_app@localhost:5432/sentinel"
    migration_database_url: str | None = None
    db_app_role: str = "sentinel_app"
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 1800
    db_statement_timeout_ms: int = 15000
    redis_url: str = "redis://localhost:6379/1"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/0"

    # --- security ----------------------------------------------------------------------------------
    jwt_secret: SecretStr = SecretStr("dev-only-change-me-dev-only-change-me-0000")
    encryption_keys: SecretStr = SecretStr("")  # comma separated Fernet keys; first encrypts
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 14
    cookie_secure: bool = False
    cookie_domain: str | None = None
    require_email_verification: bool = False
    login_max_failures: int = 10
    login_lock_minutes: int = 15
    outbound_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=list
    )  # empty = no host allow-list

    # --- email -------------------------------------------------------------------------------------
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    smtp_from: str = "SENTINEL <no-reply@sentinel.local>"

    # --- telemetry platform defaults ----------------------------------------------------------------
    allow_platform_defaults: bool = True
    prometheus_url: str | None = "http://localhost:9090"
    loki_url: str | None = "http://localhost:3100"
    tempo_url: str | None = "http://localhost:3200"
    grafana_url: str | None = "http://localhost:3001"
    telemetry_timeout_seconds: float = 10.0
    telemetry_retries: int = 2
    telemetry_cache_seconds: int = 10

    # --- self observability ------------------------------------------------------------------------
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str = "http://localhost:4318"

    # --- AI ----------------------------------------------------------------------------------------
    llm_provider: Literal["none", "anthropic", "openai", "openai_compatible"] = "none"
    llm_model: str = ""
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_max_output_tokens: int = 2000
    llm_max_input_chars: int = 60000
    llm_price_per_1k_input_usd: float = 0.003
    llm_price_per_1k_output_usd: float = 0.015

    # --- sandbox / demo ----------------------------------------------------------------------------
    sandbox_controller_url: str | None = "http://localhost:8095"
    sandbox_controller_token: SecretStr | None = None
    demo_admin_email: str = "admin@sentinel.dev"
    demo_admin_password: SecretStr | None = None
    demo_alertmanager_token: SecretStr | None = None
    demo_deploy_token: SecretStr | None = None
    demo_gateway_url: str = "http://localhost:8080"

    # --- engines -----------------------------------------------------------------------------------
    detection_interval_seconds: int = 30
    dependency_discovery_interval_seconds: int = 120
    health_snapshot_interval_seconds: int = 60
    evaluation_dataset_dir: str = "../evaluation/datasets"
    export_dir: str = "/tmp/sentinel-exports"  # noqa: S108  # nosec B108 - dev default; containers use /data/exports
    org_deletion_grace_days: int = 7

    # --- rate limits (defaults, per minute) ----------------------------------------------------------
    rate_limit_login_per_ip: int = 20
    rate_limit_register_per_ip: int = 10
    rate_limit_default_per_user: int = 600
    rate_limit_ai_per_user: int = 20

    @field_validator("cors_origins", "outbound_allowed_hosts", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.env == "production":
            secret = self.jwt_secret.get_secret_value()
            if secret.startswith("dev-only") or len(secret) < 32:
                raise ValueError("SENTINEL_JWT_SECRET must be set to a random value of >= 32 characters")
            if not self.encryption_keys.get_secret_value():
                raise ValueError("SENTINEL_ENCRYPTION_KEYS must be set in production")
            if not self.cookie_secure:
                raise ValueError("SENTINEL_COOKIE_SECURE must be true in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
