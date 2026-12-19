from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_db_session,
    get_gemini_client,
    get_redis_service,
)
from app.db.session import check_database_health
from app.integrations.llm.gemini_client import GeminiClient
from app.schemas.chat import (
    DependencyHealth,
    HealthResponse,
    LLMHealthSummary,
)
from app.services.redis_service import RedisService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def get_health(
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
    redis_service: RedisService = Depends(get_redis_service),
    gemini_client: GeminiClient = Depends(get_gemini_client),
) -> HealthResponse:
    """Return service health along with Postgres, Redis, and non-secret Gemini status."""
    db_ok = await check_database_health(session)
    redis_ok = await redis_service.ping()

    overall = "ok" if (db_ok and redis_ok) else "degraded"
    return HealthResponse(
        status=overall,
        database=DependencyHealth(status="ok" if db_ok else "unavailable"),
        redis=DependencyHealth(status="ok" if redis_ok else "unavailable"),
        llm=LLMHealthSummary(
            provider="google",
            model=settings.google_model,
            configured=gemini_client.is_configured(),
        ),
    )
