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

    # LLM Provider Credentials (never expose outside provider layer)
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    google_api_key: str = ""
    deepseek_api_key: str = ""

    # LLM Defaults & Model IDs
    default_llm_provider: str = "openai"
    default_llm_model: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_model: str = "claude-3-5-sonnet-latest"
    google_model: str = "gemini-2.5-flash"
    deepseek_model: str = "deepseek-chat"
    deepseek_models: Annotated[list[str], NoDecode] = ["deepseek-chat", "deepseek-reasoner"]
    deepseek_base_url: str = "https://api.deepseek.com"

    # Timeouts & Failover
    request_timeout_seconds: float = 60.0
    llm_failover_enabled: bool = True
    llm_failover_order: Annotated[list[str], NoDecode] = [
        "openai",
        "anthropic",
        "google",
        "deepseek",
    ]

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

    @field_validator("deepseek_models", mode="before")
    @classmethod
    def parse_deepseek_models(cls, value: object) -> list[str]:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return ["deepseek-chat", "deepseek-reasoner"]
            if raw.startswith("["):
                parsed = json.loads(raw)
                return [str(v).strip() for v in parsed if str(v).strip()]
            return [item.strip() for item in raw.split(",") if item.strip()]
        return ["deepseek-chat", "deepseek-reasoner"]

    @field_validator("llm_failover_order", mode="before")
    @classmethod
    def parse_failover_order(cls, value: object) -> list[str]:
        if isinstance(value, list):
            return [str(v).strip().lower() for v in value if str(v).strip()]
        if isinstance(value, str):
            return [item.strip().lower() for item in value.split(",") if item.strip()]
        return ["openai", "anthropic", "google", "deepseek"]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
