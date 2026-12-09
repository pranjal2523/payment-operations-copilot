from __future__ import annotations

from app.core.exceptions import BadRequestError, ServiceUnavailableError
from app.services.model_registry import ModelRegistry, RegisteredModel


class ModelSelectionService:
    """Resolves and validates the model selected for a chat request."""

    def __init__(self, model_registry: ModelRegistry) -> None:
        self._model_registry = model_registry

    def resolve_model(self, requested_model_id: str | None) -> RegisteredModel:
        """Return the validated model entry or raise an appropriate application error."""
        target_id = (
            requested_model_id.strip()
            if requested_model_id and requested_model_id.strip()
            else self._model_registry.get_default_model_id()
        )
        entry = self._model_registry.get_entry(target_id)
        if entry is None:
            raise BadRequestError(
                f"Model '{target_id}' is not registered.",
                code="unknown_model",
            )
        if not self._model_registry.is_available(entry):
            raise ServiceUnavailableError(
                f"Model '{entry.display_name}' is not configured or available.",
                code="model_unavailable",
            )
        return entry
