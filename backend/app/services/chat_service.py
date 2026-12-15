from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from app.core.config import Settings
from app.models.conversation import Conversation
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.llm import LLMMessage, LLMRequest, LLMStreamEventType, LLMUsage
from app.services.conversation_service import ConversationService
from app.services.llm_orchestrator import LLMOrchestrator
from app.services.model_registry import RegisteredModel
from app.services.model_selection_service import ModelSelectionService

logger = logging.getLogger(__name__)


@dataclass
class PreparedStreamContext:
    """Validated conversation and model context ready for SSE streaming."""

    conversation: Conversation
    user_message_id: str
    selected_model: RegisteredModel
    llm_request: LLMRequest


def _usage_to_dict(usage: LLMUsage | None) -> dict[str, int] | None:
    if usage is None:
        return None
    data = {
        key: value
        for key, value in {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
        }.items()
        if value is not None
    }
    return data or None


def _sse_frame(event_name: str, payload: dict[str, object]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


class ChatService:
    """Coordinates conversation history, model selection, LLM orchestration, and SSE framing."""

    def __init__(
        self,
        settings: Settings,
        conversation_service: ConversationService,
        model_selection_service: ModelSelectionService,
        orchestrator: LLMOrchestrator,
    ) -> None:
        self._settings = settings
        self._conversation_service = conversation_service
        self._model_selection_service = model_selection_service
        self._orchestrator = orchestrator

    def _build_llm_request(self, messages: list[LLMMessage], model_name: str) -> LLMRequest:
        return LLMRequest(
            model=model_name,
            system_instructions=self._settings.system_prompt,
            messages=messages,
            timeout_seconds=self._settings.request_timeout_seconds,
        )

    @staticmethod
    def _history_to_llm_messages(conversation_messages: list[object]) -> list[LLMMessage]:
        history: list[LLMMessage] = []
        for msg in conversation_messages:
            role = getattr(msg, "role", "user")
            content = getattr(msg, "content", "")
            if role in ("user", "assistant") and content:
                history.append(LLMMessage(role=role, content=content))
        return history

    async def handle_chat(self, payload: ChatRequest) -> ChatResponse:
        """Execute a complete non-streaming chat turn and persist both messages."""
        selected_model = await self._model_selection_service.resolve_model_async(payload.model)
        conversation = await self._conversation_service.get_or_create_conversation(
            payload.conversation_id,
            payload.message,
        )
        prior_messages = list(conversation.messages) if payload.conversation_id else []
        await self._conversation_service.save_user_message(conversation, payload.message)

        llm_messages = self._history_to_llm_messages(prior_messages)
        llm_messages.append(LLMMessage(role="user", content=payload.message))
        llm_request = self._build_llm_request(llm_messages, selected_model.model_name)

        result = await self._orchestrator.generate(selected_model, llm_request)
        usage_dict = _usage_to_dict(result.response.usage)

        assistant_msg = await self._conversation_service.save_assistant_message(
            conversation=conversation,
            content=result.response.content,
            provider=result.response.provider,
            model=result.actual_model_id,
            usage_metadata=usage_dict,
            finish_reason=result.response.finish_reason,
        )

        return ChatResponse(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            content=result.response.content,
            provider=result.response.provider,
            model=result.actual_model_id,
            finish_reason=result.response.finish_reason,
            usage_metadata=usage_dict,
            failover_used=result.failover_used,
            failover_reason=result.failover_reason,
        )

    async def prepare_stream(self, payload: ChatRequest) -> PreparedStreamContext:
        """Validate model & conversation and persist the user message before opening SSE."""
        selected_model = await self._model_selection_service.resolve_model_async(payload.model)
        conversation = await self._conversation_service.get_or_create_conversation(
            payload.conversation_id,
            payload.message,
        )
        prior_messages = list(conversation.messages) if payload.conversation_id else []
        user_msg = await self._conversation_service.save_user_message(
            conversation,
            payload.message,
        )

        llm_messages = self._history_to_llm_messages(prior_messages)
        llm_messages.append(LLMMessage(role="user", content=payload.message))
        llm_request = self._build_llm_request(llm_messages, selected_model.model_name)

        return PreparedStreamContext(
            conversation=conversation,
            user_message_id=user_msg.id,
            selected_model=selected_model,
            llm_request=llm_request,
        )

    async def stream_chat(
        self,
        context: PreparedStreamContext,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncIterator[str]:
        """Yield genuine SSE events for a prepared streaming chat turn."""
        conversation = context.conversation
        selected_model = context.selected_model
        llm_request = context.llm_request

        yield _sse_frame(
            "activity",
            {
                "step": "preparing_request",
                "label": "Preparing your request",
                "status": "completed",
            },
        )
        yield _sse_frame(
            "activity",
            {
                "step": "sending_to_model",
                "label": "Sending request to the language model",
                "status": "in_progress",
            },
        )

        pending_assistant_id = str(uuid.uuid4())
        accumulated_parts: list[str] = []
        usage_dict: dict[str, int] | None = None
        finish_reason: str | None = None
        actual_provider = selected_model.vendor
        actual_model_id = selected_model.id
        failover_used = False
        failover_reason: str | None = None
        generating_activity_sent = False

        try:
            async for chunk in self._orchestrator.stream(selected_model, llm_request):
                if await is_disconnected():
                    logger.info(
                        "Client disconnected during SSE stream; aborting persistence",
                        extra={"extra_fields": {"conversation_id": conversation.id}},
                    )
                    return

                event = chunk.event
                actual_model_id = chunk.actual_model_id
                failover_used = chunk.failover_used
                failover_reason = chunk.failover_reason
                if event.provider:
                    actual_provider = event.provider

                if event.type == LLMStreamEventType.STARTED:
                    yield _sse_frame(
                        "activity",
                        {
                            "step": "sending_to_model",
                            "label": "Sending request to the language model",
                            "status": "completed",
                        },
                    )
                    yield _sse_frame(
                        "stream_started",
                        {
                            "conversation_id": conversation.id,
                            "user_message_id": context.user_message_id,
                            "message_id": pending_assistant_id,
                            "requested_model": chunk.requested_model_id,
                            "provider": actual_provider,
                            "model": actual_model_id,
                            "failover_used": failover_used,
                            "failover_reason": failover_reason,
                        },
                    )
                    continue

                if event.type == LLMStreamEventType.DELTA and event.text:
                    if not generating_activity_sent:
                        generating_activity_sent = True
                        yield _sse_frame(
                            "activity",
                            {
                                "step": "generating_response",
                                "label": "Generating response",
                                "status": "in_progress",
                            },
                        )
                    accumulated_parts.append(event.text)
                    yield _sse_frame("delta", {"text": event.text})
                    continue

                if event.type == LLMStreamEventType.USAGE and event.usage is not None:
                    usage_dict = _usage_to_dict(event.usage)
                    if usage_dict:
                        yield _sse_frame("usage", usage_dict)
                    continue

                if event.type == LLMStreamEventType.ERROR:
                    yield _sse_frame(
                        "error",
                        {
                            "code": event.error_code or "stream_error",
                            "message": event.error_message or "Streaming failed.",
                            "retryable": event.retryable,
                            "provider": actual_provider,
                        },
                    )
                    return

                if event.type == LLMStreamEventType.COMPLETED:
                    finish_reason = event.finish_reason or "stop"
                    if event.usage is not None:
                        usage_dict = _usage_to_dict(event.usage) or usage_dict

                    full_content = "".join(accumulated_parts)
                    saved_msg = await self._conversation_service.save_assistant_message(
                        conversation=conversation,
                        content=full_content,
                        provider=actual_provider,
                        model=actual_model_id,
                        usage_metadata=usage_dict,
                        finish_reason=finish_reason,
                    )

                    yield _sse_frame(
                        "activity",
                        {
                            "step": "generating_response",
                            "label": "Generating response",
                            "status": "completed",
                        },
                    )
                    yield _sse_frame(
                        "activity",
                        {
                            "step": "response_completed",
                            "label": "Response completed",
                            "status": "completed",
                        },
                    )
                    yield _sse_frame(
                        "completed",
                        {
                            "conversation_id": conversation.id,
                            "message_id": saved_msg.id,
                            "role": "assistant",
                            "status": "completed",
                            "provider": actual_provider,
                            "model": actual_model_id,
                            "finish_reason": finish_reason,
                            "usage_metadata": usage_dict,
                            "failover_used": failover_used,
                            "failover_reason": failover_reason,
                        },
                    )
                    return
        except asyncio.CancelledError:
            logger.info(
                "SSE stream cancelled; incomplete response not persisted",
                extra={"extra_fields": {"conversation_id": conversation.id}},
            )
            raise
        except Exception as exc:
            logger.exception("Unexpected error during SSE stream: %s", type(exc).__name__)
            yield _sse_frame(
                "error",
                {
                    "code": "stream_internal_error",
                    "message": "An unexpected error occurred while streaming the response.",
                    "retryable": True,
                    "provider": actual_provider,
                },
            )
