from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import yield_db_session
from app.integrations.llm.gemini_client import GeminiClient
from app.repositories.conversation_repository import ConversationRepository
from app.services.chat_service import ChatService
from app.services.conversation_service import ConversationService
from app.services.redis_service import RedisService


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session from app state."""
    session_factory = request.app.state.session_factory
    async for session in yield_db_session(session_factory):
        yield session


def get_redis_service(request: Request) -> RedisService:
    return request.app.state.redis_service


def get_gemini_client(request: Request) -> GeminiClient:
    return request.app.state.gemini_client


def get_conversation_service(
    session: AsyncSession = Depends(get_db_session),
) -> ConversationService:
    return ConversationService(ConversationRepository(session))


def get_chat_service(
    request: Request,
    settings: Settings = Depends(get_settings),
    conversation_service: ConversationService = Depends(get_conversation_service),
    gemini_client: GeminiClient = Depends(get_gemini_client),
) -> ChatService:
    return ChatService(
        settings=settings,
        conversation_service=conversation_service,
        gemini_client=gemini_client,
        knowledge_base=request.app.state.knowledge_base,
    )
