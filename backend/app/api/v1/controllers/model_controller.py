from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.dependencies import get_model_registry
from app.schemas.model import ModelsResponse
from app.services.model_registry import ModelRegistry

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=ModelsResponse)
async def list_models(
    model_registry: ModelRegistry = Depends(get_model_registry),
) -> ModelsResponse:
    """Return registered models and their current availability."""
    return ModelsResponse(models=model_registry.list_models())
