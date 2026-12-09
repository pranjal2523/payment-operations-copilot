from __future__ import annotations

from app.core.config import Settings
from app.integrations.llm.base import LLMProviderError
from app.services.model_registry import ModelRegistry, RegisteredModel


class FailoverService:
    """Determines eligible fallback models and retryability for LLM failures."""

    def __init__(self, settings: Settings, model_registry: ModelRegistry) -> None:
        self._settings = settings
        self._model_registry = model_registry

    @property
    def enabled(self) -> bool:
        return self._settings.llm_failover_enabled

    def can_failover(self, error: LLMProviderError) -> bool:
        """Only transient/retryable provider failures may trigger failover."""
        return self.enabled and error.retryable

    def get_candidate_chain(self, primary: RegisteredModel) -> list[RegisteredModel]:
        """Build ordered execution list starting with primary, then eligible fallbacks."""
        candidates: list[RegisteredModel] = [primary]
        if not self.enabled:
            return candidates

        seen_ids = {primary.id}
        for provider_name in self._settings.llm_failover_order:
            entry = self._model_registry.get_by_provider(provider_name)
            if entry is None or entry.id in seen_ids:
                continue
            if self._model_registry.is_available(entry):
                candidates.append(entry)
                seen_ids.add(entry.id)
        return candidates
