from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Payment Operations Copilot"
    api_v1_prefix: str = "/api/v1"
    environment: str = "development"
    log_level: str = "INFO"

    # Database & Redis
    database_url: str = (
        "postgresql+asyncpg://copilot:copilot_dev_password@localhost:5432/payment_copilot"
    )
    redis_url: str = "redis://localhost:6379/0"

    # CORS
    backend_cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # AWS Bedrock Credentials & Region (never expose outside provider layer)
    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_session_token: str = ""
    aws_profile: str = ""

    # Bedrock Model Discovery & Defaults
    bedrock_default_model: str = ""
    bedrock_discover_models: bool = True
    bedrock_model_cache_ttl_seconds: int = 300
    bedrock_fallback_model: str = ""

    # Timeouts & Failover
    request_timeout_seconds: float = 60.0
    llm_failover_enabled: bool = True

    system_prompt: str = (
        "You are Payment Operations Copilot, an expert assistant helping engineers "
        "and payment operations teams understand payment systems, UPI, gateways, "
        "settlements, routing, and transaction performance. Provide clear, accurate, "
        "well-structured answers."
    )

    @field_validator("backend_cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                return [str(v).strip() for v in parsed if str(v).strip()]
            return [item.strip() for item in raw.split(",") if item.strip()]
        return []


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
