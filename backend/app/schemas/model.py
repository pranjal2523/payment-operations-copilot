from __future__ import annotations

from pydantic import BaseModel


class ModelInfo(BaseModel):
    """Public metadata for a registered LLM model."""

    id: str
    provider: str
    model_name: str
    display_name: str
    available: bool
    supports_streaming: bool
    is_default: bool


class ModelsResponse(BaseModel):
    """Response payload for GET /api/v1/models."""

    models: list[ModelInfo]
