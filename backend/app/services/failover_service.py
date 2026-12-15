from __future__ import annotations

from app.core.config import Settings
from app.integrations.llm.base import LLMProviderError
from app.services.model_registry import ModelRegistry, RegisteredModel


class FailoverService:
    """Determines eligible Bedrock fallback models and retryability for transient failures."""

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
        """Build ordered execution list starting with primary, plus optional configured fallback."""
        candidates: list[RegisteredModel] = [primary]
        if not self.enabled:
            return candidates

        fallback_id = self._settings.bedrock_fallback_model.strip()
        if fallback_id and fallback_id != primary.id:
            fallback_entry = self._model_registry.get_entry(fallback_id)
            if fallback_entry is not None and self._model_registry.is_available(fallback_entry):
                candidates.append(fallback_entry)
        return candidates
