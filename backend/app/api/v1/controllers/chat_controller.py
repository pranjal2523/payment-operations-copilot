from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.core.dependencies import get_chat_service
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def create_chat(
    payload: ChatRequest,
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    """Execute a non-streaming chat request and return the completed response."""
    return await chat_service.handle_chat(payload)


@router.post("/stream")
async def stream_chat(
    payload: ChatRequest,
    request: Request,
    chat_service: ChatService = Depends(get_chat_service),
) -> StreamingResponse:
    """Stream real-time LLM response chunks and status updates via SSE."""
    prepared = await chat_service.prepare_stream(payload)
    return StreamingResponse(
        chat_service.stream_chat(prepared, request.is_disconnected),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
