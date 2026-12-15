from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_db_session,
    get_model_registry,
    get_provider_registry,
    get_redis_service,
)
from app.db.session import check_database_health
from app.integrations.llm.registry import ProviderRegistry
from app.schemas.chat import (
    DependencyHealth,
    HealthResponse,
    LLMHealthSummary,
    ProviderConfigHealth,
)
from app.services.model_registry import ModelRegistry
from app.services.redis_service import RedisService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def get_health(
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
    redis_service: RedisService = Depends(get_redis_service),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    model_registry: ModelRegistry = Depends(get_model_registry),
) -> HealthResponse:
    """Return service health along with Postgres, Redis, and non-secret Bedrock status."""
    db_ok = await check_database_health(session)
    redis_ok = await redis_service.ping()
    await model_registry.ensure_loaded()

    provider_statuses = {
        name: ProviderConfigHealth(configured=provider.validate_configuration())
        for name, provider in provider_registry.all().items()
    }

    overall = "ok" if (db_ok and redis_ok) else "degraded"
    return HealthResponse(
        status=overall,
        database=DependencyHealth(status="ok" if db_ok else "unavailable"),
        redis=DependencyHealth(status="ok" if redis_ok else "unavailable"),
        llm=LLMHealthSummary(
            default_provider="bedrock",
            default_model=model_registry.get_default_model_id(),
            failover_enabled=settings.llm_failover_enabled,
            providers=provider_statuses,
        ),
    )
