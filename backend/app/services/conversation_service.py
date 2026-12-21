from __future__ import annotations

from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation, Message
from app.repositories.conversation_repository import ConversationRepository


def _derive_title(first_message: str) -> str:
    cleaned = " ".join(first_message.strip().split())
    if len(cleaned) <= 72:
        return cleaned or "New Chat"
    return f"{cleaned[:69].rstrip()}..."


class ConversationService:
    """Business logic for creating, listing, and loading persisted conversations."""

    def __init__(self, repository: ConversationRepository) -> None:
        self._repository = repository

    async def list_conversations(self) -> list[Conversation]:
        return await self._repository.list_conversations()

    async def get_conversation(self, conversation_id: str) -> Conversation:
        conversation = await self._repository.get_conversation(conversation_id)
        if conversation is None:
            raise NotFoundError(
                f"Conversation '{conversation_id}' was not found.",
                code="conversation_not_found",
            )
        return conversation

    async def get_or_create_conversation(
        self,
        conversation_id: str | None,
        initial_message: str,
    ) -> Conversation:
        if conversation_id:
            return await self.get_conversation(conversation_id)
        return await self._repository.create_conversation(title=_derive_title(initial_message))

    async def save_user_message(
        self,
        conversation: Conversation,
        content: str,
    ) -> Message:
        message = await self._repository.add_message(
            conversation=conversation,
            role="user",
            content=content,
        )
        await self._repository.commit()
        return message

    async def save_assistant_message(
        self,
        *,
        conversation: Conversation,
        content: str,
        provider: str,
        model: str,
        usage_metadata: dict[str, int] | None,
        finish_reason: str | None,
        citations: list[dict] | None = None,
    ) -> Message:
        message = await self._repository.add_message(
            conversation=conversation,
            role="assistant",
            content=content,
            provider=provider,
            model=model,
            usage_metadata=usage_metadata,
            finish_reason=finish_reason,
            citations=citations,
        )
        await self._repository.commit()
        return message
