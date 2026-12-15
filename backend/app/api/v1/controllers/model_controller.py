from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import get_model_registry
from app.schemas.model import ModelsResponse
from app.services.model_registry import ModelRegistry

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=ModelsResponse)
async def list_models(
    refresh: bool = Query(default=False, description="Force refresh of Bedrock model catalog"),
    model_registry: ModelRegistry = Depends(get_model_registry),
) -> ModelsResponse:
    """Return available AWS Bedrock models with Qwen selected by default."""
    models = await model_registry.list_models_async(refresh=refresh)
    return ModelsResponse(models=models)
