from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import yield_db_session
from app.integrations.llm.registry import ProviderRegistry
from app.repositories.conversation_repository import ConversationRepository
from app.services.chat_service import ChatService
from app.services.conversation_service import ConversationService
from app.services.failover_service import FailoverService
from app.services.llm_orchestrator import LLMOrchestrator
from app.services.model_registry import ModelRegistry
from app.services.model_selection_service import ModelSelectionService
from app.services.redis_service import RedisService


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session from app state."""
    session_factory = request.app.state.session_factory
    async for session in yield_db_session(session_factory):
        yield session


def get_redis_service(request: Request) -> RedisService:
    return request.app.state.redis_service


def get_provider_registry(request: Request) -> ProviderRegistry:
    return request.app.state.provider_registry


def get_model_registry(request: Request) -> ModelRegistry:
    return request.app.state.model_registry


def get_conversation_service(
    session: AsyncSession = Depends(get_db_session),
) -> ConversationService:
    return ConversationService(ConversationRepository(session))


def get_model_selection_service(
    model_registry: ModelRegistry = Depends(get_model_registry),
) -> ModelSelectionService:
    return ModelSelectionService(model_registry)


def get_failover_service(
    settings: Settings = Depends(get_settings),
    model_registry: ModelRegistry = Depends(get_model_registry),
) -> FailoverService:
    return FailoverService(settings, model_registry)


def get_llm_orchestrator(
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    failover_service: FailoverService = Depends(get_failover_service),
) -> LLMOrchestrator:
    return LLMOrchestrator(provider_registry, failover_service)


def get_chat_service(
    settings: Settings = Depends(get_settings),
    conversation_service: ConversationService = Depends(get_conversation_service),
    model_selection_service: ModelSelectionService = Depends(get_model_selection_service),
    orchestrator: LLMOrchestrator = Depends(get_llm_orchestrator),
) -> ChatService:
    return ChatService(
        settings=settings,
        conversation_service=conversation_service,
        model_selection_service=model_selection_service,
        orchestrator=orchestrator,
    )
