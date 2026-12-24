from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from app.core.config import Settings
from app.core.exceptions import BadRequestError, ServiceUnavailableError
from app.integrations.llm.gemini_client import (
    GeminiClient,
    GeminiError,
    SearchCall,
    SearchResult,
)
from app.models.conversation import Conversation
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.llm import (
    LLMMessage,
    LLMRequest,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)
from app.services.conversation_service import ConversationService
from app.services.grounding import MARKER, RULES, Grounding, KnowledgeBase
from app.services.query_planner import IDENTIFIER

logger = logging.getLogger(__name__)


@dataclass
class PreparedStreamContext:
    """Validated conversation and Gemini request context ready for SSE streaming."""

    conversation: Conversation
    user_message_id: str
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
    """Coordinates conversation history, Gemini invocation, and SSE framing."""

    def __init__(
        self,
        settings: Settings,
        conversation_service: ConversationService,
        gemini_client: GeminiClient,
        knowledge_base: KnowledgeBase,
    ) -> None:
        self._settings = settings
        self._conversation_service = conversation_service
        self._gemini_client = gemini_client
        self._knowledge_base = knowledge_base

    def _build_llm_request(self, messages: list[LLMMessage]) -> LLMRequest:
        return LLMRequest(
            model=self._settings.google_model,
            system_instructions=self._settings.system_prompt + "\n" + RULES,
            messages=messages,
        )

    @staticmethod
    def _history_to_llm_messages(
        conversation_messages: list[object],
    ) -> list[LLMMessage]:
        history: list[LLMMessage] = []
        for msg in conversation_messages:
            role = getattr(msg, "role", "user")
            content = getattr(msg, "content", "")
            if role == "assistant":
                content = MARKER.sub("", content).strip()
            if role in ("user", "assistant") and content:
                history.append(LLMMessage(role=role, content=content))
        return history

    def _ensure_gemini_ready(self) -> None:
        if not self._gemini_client.is_configured():
            raise ServiceUnavailableError(
                "Google Gemini API key is not configured.",
                code="missing_credentials",
            )

    async def _search_documents(
        self, request: LLMRequest, call: SearchCall
    ) -> Grounding:
        original = request.messages[-1].content
        # Never let a model change an exact ID or invent one during routing.
        query = (
            original
            if IDENTIFIER.search(original) or IDENTIFIER.search(call.query)
            else call.query
        )
        hits = await self._knowledge_base.search(query, request.messages[:-1])
        return Grounding(hits)

    async def handle_chat(self, payload: ChatRequest) -> ChatResponse:
        """Execute a complete non-streaming Gemini chat turn and persist both messages."""
        context = await self.prepare_stream(payload)
        conversation = context.conversation
        grounding = Grounding([])
        try:
            result = await self._gemini_client.generate(
                context.llm_request, allow_search=True
            )
            if isinstance(result, SearchCall):
                grounding = await self._search_documents(context.llm_request, result)
                result = await self._gemini_client.generate(
                    context.llm_request,
                    result=SearchResult(result, grounding.references()),
                )
                if isinstance(result, SearchCall):
                    raise GeminiError(
                        "Repeated search request.", code="invalid_tool_call"
                    )
        except GeminiError as exc:
            if not exc.retryable and exc.code == "invalid_request":
                raise BadRequestError(exc.message, code=exc.code) from exc
            raise ServiceUnavailableError(exc.message, code=exc.code) from exc

        content = grounding.feed(result.content, final=True)
        citations = grounding.citations()
        usage_dict = _usage_to_dict(result.usage)
        assistant_msg = await self._conversation_service.save_assistant_message(
            conversation=conversation,
            content=content,
            citations=citations,
            provider=result.provider,
            model=result.model,
            usage_metadata=usage_dict,
            finish_reason=result.finish_reason,
        )

        return ChatResponse(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            content=content,
            citations=citations,
            provider=result.provider,
            model=result.model,
            finish_reason=result.finish_reason,
            usage_metadata=usage_dict,
        )

    async def prepare_stream(self, payload: ChatRequest) -> PreparedStreamContext:
        """Validate Gemini config & conversation and persist the user message before opening SSE."""
        if not payload.message.strip():
            raise BadRequestError("Enter a nonempty message.")
        self._ensure_gemini_ready()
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

        return PreparedStreamContext(
            conversation=conversation,
            user_message_id=user_msg.id,
            llm_request=self._build_llm_request(llm_messages),
        )

    async def _stream_turn(
        self, request: LLMRequest
    ) -> AsyncIterator[LLMStreamEvent | SearchCall | Grounding]:
        async for event in self._gemini_client.stream(request, allow_search=True):
            if not isinstance(event, SearchCall):
                yield event
                continue
            yield event
            grounding = await self._search_documents(request, event)
            yield grounding
            result = SearchResult(event, grounding.references())
            async for answer in self._gemini_client.stream(request, result=result):
                if isinstance(answer, SearchCall):
                    raise GeminiError(
                        "Repeated search request.", code="invalid_tool_call"
                    )
                if answer.type != LLMStreamEventType.STARTED:
                    yield answer
            return

    async def stream_chat(
        self,
        context: PreparedStreamContext,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncIterator[str]:
        """Yield genuine SSE events from Gemini and persist assistant message on completion only."""
        conversation = context.conversation
        llm_request = context.llm_request

        yield _sse_frame(
            "activity",
            {
                "step": "preparing_request",
                "label": "Preparing your request",
                "status": "completed",
            },
        )
        if await is_disconnected():
            return
        grounding = Grounding([])
        yield _sse_frame(
            "activity",
            {
                "step": "sending_to_model",
                "label": "Sending request to Gemini",
                "status": "in_progress",
            },
        )

        pending_assistant_id = str(uuid.uuid4())
        accumulated_parts: list[str] = []
        usage_dict: dict[str, int] | None = None
        generating_activity_sent = False

        try:
            async for event in self._stream_turn(llm_request):
                if await is_disconnected():
                    logger.info(
                        "Client disconnected during SSE stream; aborting persistence",
                        extra={"extra_fields": {"conversation_id": conversation.id}},
                    )
                    return

                if isinstance(event, SearchCall):
                    yield _sse_frame(
                        "activity",
                        {
                            "step": "retrieving_sources",
                            "label": "Searching P-Pay documents",
                            "status": "in_progress",
                        },
                    )
                    if await is_disconnected():
                        return
                    continue
                if isinstance(event, Grounding):
                    grounding = event
                    yield _sse_frame(
                        "activity",
                        {
                            "step": "retrieving_sources",
                            "label": f"Retrieved {len(grounding.sources)} passages",
                            "status": "completed",
                        },
                    )
                    if await is_disconnected():
                        return
                    continue

                if event.type == LLMStreamEventType.STARTED:
                    yield _sse_frame(
                        "activity",
                        {
                            "step": "sending_to_model",
                            "label": "Sending request to Gemini",
                            "status": "completed",
                        },
                    )
                    yield _sse_frame(
                        "stream_started",
                        {
                            "conversation_id": conversation.id,
                            "user_message_id": context.user_message_id,
                            "message_id": pending_assistant_id,
                            "provider": event.provider,
                            "model": event.model,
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
                    delta = grounding.feed(event.text)
                    if delta:
                        accumulated_parts.append(delta)
                        yield _sse_frame("delta", {"text": delta})
                    continue

                if event.type == LLMStreamEventType.USAGE and event.usage is not None:
                    usage_dict = _usage_to_dict(event.usage)
                    if usage_dict:
                        yield _sse_frame("usage", usage_dict)
                    continue

                if event.type == LLMStreamEventType.COMPLETED:
                    tail = grounding.feed("", final=True)
                    if tail:
                        accumulated_parts.append(tail)
                        yield _sse_frame("delta", {"text": tail})
                    citations = grounding.citations()
                    finish_reason = event.finish_reason or "stop"
                    if event.usage is not None:
                        usage_dict = _usage_to_dict(event.usage) or usage_dict

                    saved_msg = await self._conversation_service.save_assistant_message(
                        conversation=conversation,
                        content="".join(accumulated_parts),
                        citations=citations,
                        provider=event.provider,
                        model=event.model,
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
                            "citations": citations,
                            "role": "assistant",
                            "status": "completed",
                            "provider": event.provider,
                            "model": event.model,
                            "finish_reason": finish_reason,
                            "usage_metadata": usage_dict,
                        },
                    )
                    return
        except ServiceUnavailableError as exc:
            yield _sse_frame(
                "activity",
                {
                    "step": "retrieving_sources",
                    "label": "Document search failed",
                    "status": "error",
                },
            )
            yield _sse_frame(
                "error",
                {
                    "code": exc.code,
                    "message": exc.message,
                    "retryable": True,
                    "provider": None,
                },
            )
        except asyncio.CancelledError:
            logger.info(
                "SSE stream cancelled; incomplete response not persisted",
                extra={"extra_fields": {"conversation_id": conversation.id}},
            )
            raise
        except GeminiError as exc:
            yield _sse_frame(
                "error",
                {
                    "code": exc.code,
                    "message": exc.message,
                    "retryable": exc.retryable,
                    "provider": "google",
                },
            )
        except Exception as exc:
            logger.exception(
                "Unexpected error during SSE stream: %s", type(exc).__name__
            )
            yield _sse_frame(
                "error",
                {
                    "code": "stream_internal_error",
                    "message": "An unexpected error occurred while streaming the response.",
                    "retryable": True,
                    "provider": "google",
                },
            )
