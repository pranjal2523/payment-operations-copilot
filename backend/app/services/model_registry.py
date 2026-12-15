from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from app.core.config import Settings
from app.integrations.llm.registry import ProviderRegistry
from app.schemas.model import ModelInfo

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RegisteredModel:
    """Internal catalog entry for a Bedrock foundation model or inference profile."""

    id: str
    provider: str
    vendor: str
    model_name: str
    display_name: str
    supports_streaming: bool = True


_DEFAULT_FALLBACK_MODELS: list[RegisteredModel] = [
    RegisteredModel(
        id="qwen.qwen3-32b-v1:0",
        provider="bedrock",
        vendor="qwen",
        model_name="qwen.qwen3-32b-v1:0",
        display_name="Qwen · Qwen3 32B",
        supports_streaming=True,
    ),
    RegisteredModel(
        id="qwen.qwen3-235b-a22b-2507-v1:0",
        provider="bedrock",
        vendor="qwen",
        model_name="qwen.qwen3-235b-a22b-2507-v1:0",
        display_name="Qwen · Qwen3 235B A22B",
        supports_streaming=True,
    ),
    RegisteredModel(
        id="qwen.qwen3-coder-30b-a3b-v1:0",
        provider="bedrock",
        vendor="qwen",
        model_name="qwen.qwen3-coder-30b-a3b-v1:0",
        display_name="Qwen · Qwen3 Coder 30B",
        supports_streaming=True,
    ),
    RegisteredModel(
        id="amazon.nova-lite-v1:0",
        provider="bedrock",
        vendor="amazon",
        model_name="amazon.nova-lite-v1:0",
        display_name="Amazon · Nova Lite",
        supports_streaming=True,
    ),
]


class ModelRegistry:
    """Central catalog discovering AWS Bedrock models and enforcing Qwen default selection."""

    def __init__(self, settings: Settings, provider_registry: ProviderRegistry) -> None:
        self._settings = settings
        self._provider_registry = provider_registry
        self._catalog: list[RegisteredModel] = list(_DEFAULT_FALLBACK_MODELS)
        self._last_refreshed_at: float = 0.0
        self._has_discovered: bool = False
        self._lock = asyncio.Lock()

    def _is_bedrock_configured(self) -> bool:
        provider = self._provider_registry.get("bedrock")
        return provider is not None and provider.validate_configuration()

    async def ensure_loaded(self, *, refresh: bool = False) -> None:
        """Refresh catalog from AWS Bedrock if configured and cache TTL has expired."""
        if not self._settings.bedrock_discover_models or not self._is_bedrock_configured():
            return

        now = time.monotonic()
        cache_valid = (
            self._has_discovered
            and (now - self._last_refreshed_at) < self._settings.bedrock_model_cache_ttl_seconds
        )
        if not refresh and cache_valid:
            return

        async with self._lock:
            now = time.monotonic()
            cache_valid = (
                self._has_discovered
                and (now - self._last_refreshed_at) < self._settings.bedrock_model_cache_ttl_seconds
            )
            if not refresh and cache_valid:
                return

            provider = self._provider_registry.get("bedrock")
            if provider is None:
                return

            try:
                discovered = await provider.list_available_models()
                if discovered:
                    self._catalog = [
                        RegisteredModel(
                            id=item.id,
                            provider="bedrock",
                            vendor=item.vendor,
                            model_name=item.model_name,
                            display_name=item.display_name,
                            supports_streaming=item.supports_streaming,
                        )
                        for item in discovered
                    ]
                    self._has_discovered = True
                    self._last_refreshed_at = time.monotonic()
            except Exception as exc:
                logger.warning(
                    "Bedrock model discovery failed; using fallback catalog: %s",
                    type(exc).__name__,
                )
                self._last_refreshed_at = time.monotonic()

    @staticmethod
    def _is_qwen_model(item: RegisteredModel) -> bool:
        return "qwen" in item.id.lower() or item.vendor.lower() == "qwen"

    def get_default_model_id(self) -> str:
        """Resolve default model ID, prioritizing explicit config then Qwen models."""
        configured_default = self._settings.bedrock_default_model.strip()
        if configured_default and any(item.id == configured_default for item in self._catalog):
            return configured_default

        qwen_models = [item for item in self._catalog if self._is_qwen_model(item)]
        if qwen_models:
            # Prefer non-coder general Qwen model first (e.g., qwen3-32b / qwen3-235b / qwen3-next)
            for item in qwen_models:
                if "qwen3-32b" in item.id.lower():
                    return item.id
            for item in qwen_models:
                if "coder" not in item.id.lower():
                    return item.id
            return qwen_models[0].id

        return self._catalog[0].id

    def get_entry(self, model_id: str) -> RegisteredModel | None:
        for item in self._catalog:
            if item.id == model_id:
                return item
        return None

    def is_available(self, item: RegisteredModel) -> bool:
        provider = self._provider_registry.get(item.provider)
        return provider is not None and provider.validate_configuration()

    def list_models(self) -> list[ModelInfo]:
        default_id = self.get_default_model_id()
        configured = self._is_bedrock_configured()
        return [
            ModelInfo(
                id=item.id,
                provider=item.vendor,
                model_name=item.model_name,
                display_name=item.display_name,
                available=configured,
                supports_streaming=item.supports_streaming,
                is_default=(item.id == default_id),
            )
            for item in self._catalog
        ]

    async def list_models_async(self, *, refresh: bool = False) -> list[ModelInfo]:
        await self.ensure_loaded(refresh=refresh)
        return self.list_models()
