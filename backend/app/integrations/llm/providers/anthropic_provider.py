from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
)

from app.integrations.llm.base import (
    BaseLLMProvider,
    LLMNonRetryableError,
    LLMProviderError,
    LLMRetryableError,
)
from app.schemas.llm import (
    LLMCapabilities,
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude adapter backed by the official AsyncAnthropic SDK."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, client: AsyncAnthropic | None = None) -> None:
        self._api_key = api_key.strip()
        self._client = client

    def _get_client(self, timeout_seconds: float) -> AsyncAnthropic:
        if not self.validate_configuration():
            raise LLMNonRetryableError(
                "Anthropic API key is not configured.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        if self._client is not None:
            return self._client
        return AsyncAnthropic(api_key=self._api_key, timeout=timeout_seconds)

    def validate_configuration(self) -> bool:
        return bool(self._api_key)

    def get_capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(
            provider=self.provider_name,
            supports_streaming=True,
            supports_system_prompt=True,
            supports_usage_in_stream=True,
        )

    def _build_messages(self, request: LLMRequest) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        for msg in request.messages:
            if msg.role == "system":
                continue
            messages.append({"role": msg.role, "content": msg.content})
        return messages

    def _translate_error(self, exc: Exception) -> LLMProviderError:
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
            return LLMNonRetryableError(
                "Anthropic authentication failed.",
                provider=self.provider_name,
                code="authentication_error",
            )
        if isinstance(exc, BadRequestError):
            return LLMNonRetryableError(
                f"Anthropic rejected the request: {exc.message}",
                provider=self.provider_name,
                code="invalid_request",
            )
        if isinstance(exc, RateLimitError):
            return LLMRetryableError(
                "Anthropic rate limit reached.",
                provider=self.provider_name,
                code="rate_limit",
            )
        if isinstance(exc, APITimeoutError):
            return LLMRetryableError(
                "Anthropic request timed out.",
                provider=self.provider_name,
                code="timeout",
            )
        if isinstance(exc, APIConnectionError):
            return LLMRetryableError(
                "Unable to connect to Anthropic.",
                provider=self.provider_name,
                code="connection_error",
            )
        if isinstance(exc, InternalServerError):
            return LLMRetryableError(
                "Anthropic encountered a temporary server error.",
                provider=self.provider_name,
                code="server_error",
            )
        if isinstance(exc, APIStatusError):
            if exc.status_code >= 500 or exc.status_code == 429:
                return LLMRetryableError(
                    f"Anthropic temporary error (HTTP {exc.status_code}).",
                    provider=self.provider_name,
                    code="server_error",
                )
            return LLMNonRetryableError(
                f"Anthropic request error (HTTP {exc.status_code}).",
                provider=self.provider_name,
                code="invalid_request",
            )
        return LLMRetryableError(
            "Unexpected Anthropic communication failure.",
            provider=self.provider_name,
            code="provider_error",
        )

    @staticmethod
    def _extract_usage(usage_obj: Any) -> LLMUsage | None:
        if usage_obj is None:
            return None
        input_tokens = getattr(usage_obj, "input_tokens", None)
        output_tokens = getattr(usage_obj, "output_tokens", None)
        total = None
        if input_tokens is not None and output_tokens is not None:
            total = input_tokens + output_tokens
        return LLMUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        client = self._get_client(request.timeout_seconds)
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": self._build_messages(request),
            "max_tokens": request.max_output_tokens or 2048,
        }
        if request.system_instructions:
            kwargs["system"] = request.system_instructions
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature

        try:
            response = await client.messages.create(**kwargs)
        except Exception as exc:
            raise self._translate_error(exc) from exc

        text_parts = [
            getattr(block, "text", "")
            for block in (getattr(response, "content", None) or [])
            if getattr(block, "type", None) == "text"
        ]
        return LLMResponse(
            content="".join(text_parts),
            provider=self.provider_name,
            model=getattr(response, "model", None) or request.model,
            finish_reason=getattr(response, "stop_reason", None),
            usage=self._extract_usage(getattr(response, "usage", None)),
            request_id=getattr(response, "id", None),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        client = self._get_client(request.timeout_seconds)
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": self._build_messages(request),
            "max_tokens": request.max_output_tokens or 2048,
        }
        if request.system_instructions:
            kwargs["system"] = request.system_instructions
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature

        started_emitted = False
        try:
            async with client.messages.stream(**kwargs) as stream:
                started_emitted = True
                yield LLMStreamEvent(
                    type=LLMStreamEventType.STARTED,
                    provider=self.provider_name,
                    model=request.model,
                )
                async for text in stream.text_stream:
                    if text:
                        yield LLMStreamEvent(
                            type=LLMStreamEventType.DELTA,
                            text=text,
                            provider=self.provider_name,
                            model=request.model,
                        )
                final_msg = await stream.get_final_message()
                usage = self._extract_usage(getattr(final_msg, "usage", None))
                if usage is not None:
                    yield LLMStreamEvent(
                        type=LLMStreamEventType.USAGE,
                        provider=self.provider_name,
                        model=getattr(final_msg, "model", None) or request.model,
                        usage=usage,
                    )
                yield LLMStreamEvent(
                    type=LLMStreamEventType.COMPLETED,
                    provider=self.provider_name,
                    model=getattr(final_msg, "model", None) or request.model,
                    finish_reason=getattr(final_msg, "stop_reason", None) or "end_turn",
                    usage=usage,
                    request_id=getattr(final_msg, "id", None),
                )
        except Exception as exc:
            translated = self._translate_error(exc)
            if not started_emitted:
                raise translated from exc
            raise translated from exc
