from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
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


class OpenAIProvider(BaseLLMProvider):
    """OpenAI adapter backed by the official AsyncOpenAI SDK."""

    provider_name = "openai"

    def __init__(
        self,
        api_key: str,
        client: AsyncOpenAI | None = None,
        *,
        base_url: str | None = None,
        provider_name: str = "openai",
        provider_label: str = "OpenAI",
    ) -> None:
        self._api_key = api_key.strip()
        self._client = client
        self._base_url = base_url
        self.provider_name = provider_name
        self._provider_label = provider_label

    def _get_client(self, timeout_seconds: float) -> AsyncOpenAI:
        if not self.validate_configuration():
            raise LLMNonRetryableError(
                f"{self._provider_label} API key is not configured.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        if self._client is not None:
            return self._client
        client_kwargs: dict[str, Any] = {
            "api_key": self._api_key,
            "timeout": timeout_seconds,
        }
        if self._base_url:
            client_kwargs["base_url"] = self._base_url
        return AsyncOpenAI(**client_kwargs)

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
        if request.system_instructions:
            messages.append({"role": "system", "content": request.system_instructions})
        for msg in request.messages:
            messages.append({"role": msg.role, "content": msg.content})
        return messages

    def _translate_error(self, exc: Exception) -> LLMProviderError:
        label = self._provider_label
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
            return LLMNonRetryableError(
                f"{label} authentication failed.",
                provider=self.provider_name,
                code="authentication_error",
            )
        if isinstance(exc, BadRequestError):
            return LLMNonRetryableError(
                f"{label} rejected the request: {exc.message}",
                provider=self.provider_name,
                code="invalid_request",
            )
        if isinstance(exc, RateLimitError):
            return LLMRetryableError(
                f"{label} rate limit reached.",
                provider=self.provider_name,
                code="rate_limit",
            )
        if isinstance(exc, APITimeoutError):
            return LLMRetryableError(
                f"{label} request timed out.",
                provider=self.provider_name,
                code="timeout",
            )
        if isinstance(exc, APIConnectionError):
            return LLMRetryableError(
                f"Unable to connect to {label}.",
                provider=self.provider_name,
                code="connection_error",
            )
        if isinstance(exc, InternalServerError):
            return LLMRetryableError(
                f"{label} encountered a temporary server error.",
                provider=self.provider_name,
                code="server_error",
            )
        if isinstance(exc, APIStatusError):
            if exc.status_code >= 500 or exc.status_code == 429:
                return LLMRetryableError(
                    f"{label} temporary error (HTTP {exc.status_code}).",
                    provider=self.provider_name,
                    code="server_error",
                )
            return LLMNonRetryableError(
                f"{label} request error (HTTP {exc.status_code}).",
                provider=self.provider_name,
                code="invalid_request",
            )
        return LLMRetryableError(
            f"Unexpected {label} communication failure.",
            provider=self.provider_name,
            code="provider_error",
        )

    @staticmethod
    def _extract_usage(usage_obj: Any) -> LLMUsage | None:
        if usage_obj is None:
            return None
        return LLMUsage(
            input_tokens=getattr(usage_obj, "prompt_tokens", None),
            output_tokens=getattr(usage_obj, "completion_tokens", None),
            total_tokens=getattr(usage_obj, "total_tokens", None),
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        client = self._get_client(request.timeout_seconds)
        try:
            response = await client.chat.completions.create(
                model=request.model,
                messages=self._build_messages(request),
                temperature=request.temperature,
                max_tokens=request.max_output_tokens,
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        choice = response.choices[0] if response.choices else None
        content = (choice.message.content if choice and choice.message else "") or ""
        finish_reason = choice.finish_reason if choice else None
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=response.model or request.model,
            finish_reason=finish_reason,
            usage=self._extract_usage(getattr(response, "usage", None)),
            request_id=getattr(response, "id", None),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        client = self._get_client(request.timeout_seconds)
        try:
            stream = await client.chat.completions.create(
                model=request.model,
                messages=self._build_messages(request),
                temperature=request.temperature,
                max_tokens=request.max_output_tokens,
                stream=True,
                stream_options={"include_usage": True},
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider=self.provider_name,
            model=request.model,
        )

        finish_reason: str | None = None
        usage: LLMUsage | None = None
        request_id: str | None = None
        resolved_model = request.model

        try:
            async for chunk in stream:
                request_id = getattr(chunk, "id", request_id)
                if getattr(chunk, "model", None):
                    resolved_model = chunk.model
                if getattr(chunk, "usage", None) is not None:
                    usage = self._extract_usage(chunk.usage)
                    yield LLMStreamEvent(
                        type=LLMStreamEventType.USAGE,
                        provider=self.provider_name,
                        model=resolved_model,
                        usage=usage,
                    )
                choices = getattr(chunk, "choices", None) or []
                if choices:
                    choice = choices[0]
                    if getattr(choice, "finish_reason", None):
                        finish_reason = choice.finish_reason
                    delta = getattr(choice, "delta", None)
                    text = getattr(delta, "content", None) if delta else None
                    if text:
                        yield LLMStreamEvent(
                            type=LLMStreamEventType.DELTA,
                            text=text,
                            provider=self.provider_name,
                            model=resolved_model,
                        )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        yield LLMStreamEvent(
            type=LLMStreamEventType.COMPLETED,
            provider=self.provider_name,
            model=resolved_model,
            finish_reason=finish_reason or "stop",
            usage=usage,
            request_id=request_id,
        )
