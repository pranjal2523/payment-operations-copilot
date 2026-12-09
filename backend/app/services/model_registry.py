from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.integrations.llm.registry import ProviderRegistry
from app.schemas.model import ModelInfo


@dataclass(frozen=True)
class RegisteredModel:
    """Internal catalog entry for a configured LLM model."""

    id: str
    provider: str
    model_name: str
    display_name: str


class ModelRegistry:
    """Central catalog mapping configured model IDs to providers and runtime availability."""

    def __init__(self, settings: Settings, provider_registry: ProviderRegistry) -> None:
        self._settings = settings
        self._provider_registry = provider_registry
        self._catalog: list[RegisteredModel] = [
            RegisteredModel(
                id=f"openai:{settings.openai_model}",
                provider="openai",
                model_name=settings.openai_model,
                display_name=f"OpenAI · {settings.openai_model}",
            ),
            RegisteredModel(
                id=f"anthropic:{settings.anthropic_model}",
                provider="anthropic",
                model_name=settings.anthropic_model,
                display_name=f"Claude · {settings.anthropic_model}",
            ),
            RegisteredModel(
                id=f"google:{settings.google_model}",
                provider="google",
                model_name=settings.google_model,
                display_name=f"Gemini · {settings.google_model}",
            ),
        ]

        deepseek_model_names: list[str] = [settings.deepseek_model]
        for model_name in settings.deepseek_models:
            if model_name not in deepseek_model_names:
                deepseek_model_names.append(model_name)

        for model_name in deepseek_model_names:
            self._catalog.append(
                RegisteredModel(
                    id=f"deepseek:{model_name}",
                    provider="deepseek",
                    model_name=model_name,
                    display_name=f"DeepSeek · {model_name}",
                )
            )

    def get_default_model_id(self) -> str:
        """Resolve the configured default model identifier."""
        configured_default = self._settings.default_llm_model.strip()
        if configured_default and any(item.id == configured_default for item in self._catalog):
            return configured_default

        default_provider = self._settings.default_llm_provider.strip().lower()
        for item in self._catalog:
            if item.provider == default_provider:
                return item.id
        return self._catalog[0].id

    def get_entry(self, model_id: str) -> RegisteredModel | None:
        for item in self._catalog:
            if item.id == model_id:
                return item
        return None

    def get_by_provider(self, provider_name: str) -> RegisteredModel | None:
        normalized = provider_name.strip().lower()
        for item in self._catalog:
            if item.provider == normalized:
                return item
        return None

    def is_available(self, item: RegisteredModel) -> bool:
        provider = self._provider_registry.get(item.provider)
        return provider is not None and provider.validate_configuration()

    def list_models(self) -> list[ModelInfo]:
        default_id = self.get_default_model_id()
        result: list[ModelInfo] = []
        for item in self._catalog:
            provider = self._provider_registry.get(item.provider)
            available = provider is not None and provider.validate_configuration()
            supports_streaming = (
                provider.get_capabilities().supports_streaming if provider is not None else False
            )
            result.append(
                ModelInfo(
                    id=item.id,
                    provider=item.provider,
                    model_name=item.model_name,
                    display_name=item.display_name,
                    available=available,
                    supports_streaming=supports_streaming,
                    is_default=(item.id == default_id),
                )
            )
        return result
