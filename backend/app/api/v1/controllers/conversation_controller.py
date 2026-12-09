from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.dependencies import get_conversation_service
from app.schemas.chat import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummary,
    MessageRead,
)
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=ConversationListResponse)
async def list_conversations(
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ConversationListResponse:
    """Return persisted conversations ordered by most recently updated."""
    conversations = await conversation_service.list_conversations()
    return ConversationListResponse(
        conversations=[ConversationSummary.model_validate(item) for item in conversations]
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: str,
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ConversationDetailResponse:
    """Return a single conversation and its ordered message history."""
    conversation = await conversation_service.get_conversation(conversation_id)
    return ConversationDetailResponse(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[MessageRead.model_validate(msg) for msg in conversation.messages],
    )
