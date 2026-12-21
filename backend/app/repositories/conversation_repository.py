from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.conversation import Conversation, Message


class ConversationRepository:
    """Data access operations for Conversation and Message entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_conversation(self, title: str) -> Conversation:
        conversation = Conversation(title=title)
        self._session.add(conversation)
        await self._session.flush()
        return conversation

    async def get_conversation(self, conversation_id: str) -> Conversation | None:
        stmt = (
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .options(selectinload(Conversation.messages))
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_conversations(self, limit: int = 50) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_message(
        self,
        *,
        conversation: Conversation,
        role: str,
        content: str,
        provider: str | None = None,
        model: str | None = None,
        usage_metadata: dict[str, int] | None = None,
        finish_reason: str | None = None,
        citations: list[dict] | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation.id,
            role=role,
            content=content,
            provider=provider,
            model=model,
            usage_metadata=usage_metadata,
            finish_reason=finish_reason,
            citations=citations,
        )
        conversation.updated_at = datetime.now(UTC)
        self._session.add(message)
        await self._session.flush()
        return message

    async def commit(self) -> None:
        await self._session.commit()
