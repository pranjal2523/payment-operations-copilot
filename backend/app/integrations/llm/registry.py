from __future__ import annotations

from app.integrations.llm.base import BaseLLMProvider


class ProviderRegistry:
    """In-memory registry mapping provider names to adapter instances."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseLLMProvider] = {}

    def register(self, provider: BaseLLMProvider) -> None:
        self._providers[provider.provider_name] = provider

    def get(self, provider_name: str) -> BaseLLMProvider | None:
        return self._providers.get(provider_name.lower())

    def all(self) -> dict[str, BaseLLMProvider]:
        return dict(self._providers)
