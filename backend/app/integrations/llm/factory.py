from __future__ import annotations

from app.core.config import Settings
from app.integrations.llm.providers.anthropic_provider import AnthropicProvider
from app.integrations.llm.providers.deepseek_provider import DeepSeekProvider
from app.integrations.llm.providers.gemini_provider import GeminiProvider
from app.integrations.llm.providers.openai_provider import OpenAIProvider
from app.integrations.llm.registry import ProviderRegistry


def build_provider_registry(settings: Settings) -> ProviderRegistry:
    """Instantiate and register all configured LLM provider adapters."""
    registry = ProviderRegistry()
    registry.register(OpenAIProvider(api_key=settings.openai_api_key))
    registry.register(AnthropicProvider(api_key=settings.anthropic_api_key))
    registry.register(GeminiProvider(api_key=settings.google_api_key))
    registry.register(
        DeepSeekProvider(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
        )
    )
    return registry
