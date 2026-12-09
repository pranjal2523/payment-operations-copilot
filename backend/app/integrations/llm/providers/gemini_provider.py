from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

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


class GeminiProvider(BaseLLMProvider):
    """Google Gemini adapter backed by the official google-genai SDK."""

    provider_name = "google"

    def __init__(self, api_key: str, client: Any | None = None) -> None:
        self._api_key = api_key.strip()
        self._client = client

    def _get_client(self) -> Any:
        if not self.validate_configuration():
            raise LLMNonRetryableError(
                "Google Gemini API key is not configured.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        if self._client is not None:
            return self._client
        return genai.Client(api_key=self._api_key)

    def validate_configuration(self) -> bool:
        return bool(self._api_key)

    def get_capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(
            provider=self.provider_name,
            supports_streaming=True,
            supports_system_prompt=True,
            supports_usage_in_stream=True,
        )

    def _build_contents(self, request: LLMRequest) -> list[genai_types.Content]:
        contents: list[genai_types.Content] = []
        for msg in request.messages:
            if msg.role == "system":
                continue
            role = "model" if msg.role == "assistant" else "user"
            contents.append(
                genai_types.Content(
                    role=role,
                    parts=[genai_types.Part.from_text(text=msg.content)],
                )
            )
        return contents

    def _build_config(self, request: LLMRequest) -> genai_types.GenerateContentConfig:
        return genai_types.GenerateContentConfig(
            system_instruction=request.system_instructions,
            temperature=request.temperature,
            max_output_tokens=request.max_output_tokens,
        )

    def _translate_error(self, exc: Exception) -> LLMProviderError:
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, TimeoutError):
            return LLMRetryableError(
                "Google Gemini request timed out.",
                provider=self.provider_name,
                code="timeout",
            )
        if isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None) or 500
            if code in (401, 403):
                return LLMNonRetryableError(
                    "Google Gemini authentication failed.",
                    provider=self.provider_name,
                    code="authentication_error",
                )
            if code == 400:
                return LLMNonRetryableError(
                    f"Google Gemini rejected the request: {exc}",
                    provider=self.provider_name,
                    code="invalid_request",
                )
            if code == 429:
                return LLMRetryableError(
                    "Google Gemini rate limit reached.",
                    provider=self.provider_name,
                    code="rate_limit",
                )
            if code >= 500:
                return LLMRetryableError(
                    f"Google Gemini temporary error (HTTP {code}).",
                    provider=self.provider_name,
                    code="server_error",
                )
            return LLMNonRetryableError(
                f"Google Gemini request failed (HTTP {code}).",
                provider=self.provider_name,
                code="invalid_request",
            )
        return LLMRetryableError(
            "Unexpected Google Gemini communication failure.",
            provider=self.provider_name,
            code="provider_error",
        )

    @staticmethod
    def _extract_usage(usage_obj: Any) -> LLMUsage | None:
        if usage_obj is None:
            return None
        return LLMUsage(
            input_tokens=getattr(usage_obj, "prompt_token_count", None),
            output_tokens=getattr(usage_obj, "candidates_token_count", None),
            total_tokens=getattr(usage_obj, "total_token_count", None),
        )

    @staticmethod
    def _extract_finish_reason(response: Any) -> str | None:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return None
        reason = getattr(candidates[0], "finish_reason", None)
        return str(reason).lower() if reason is not None else None

    async def generate(self, request: LLMRequest) -> LLMResponse:
        client = self._get_client()
        try:
            response = await client.aio.models.generate_content(
                model=request.model,
                contents=self._build_contents(request),
                config=self._build_config(request),
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        return LLMResponse(
            content=getattr(response, "text", None) or "",
            provider=self.provider_name,
            model=request.model,
            finish_reason=self._extract_finish_reason(response) or "stop",
            usage=self._extract_usage(getattr(response, "usage_metadata", None)),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        client = self._get_client()
        try:
            stream = await client.aio.models.generate_content_stream(
                model=request.model,
                contents=self._build_contents(request),
                config=self._build_config(request),
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider=self.provider_name,
            model=request.model,
        )

        usage: LLMUsage | None = None
        finish_reason: str | None = None

        try:
            async for chunk in stream:
                chunk_usage = self._extract_usage(getattr(chunk, "usage_metadata", None))
                if chunk_usage is not None:
                    usage = chunk_usage
                chunk_finish = self._extract_finish_reason(chunk)
                if chunk_finish is not None:
                    finish_reason = chunk_finish
                text = getattr(chunk, "text", None)
                if text:
                    yield LLMStreamEvent(
                        type=LLMStreamEventType.DELTA,
                        text=text,
                        provider=self.provider_name,
                        model=request.model,
                    )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        if usage is not None:
            yield LLMStreamEvent(
                type=LLMStreamEventType.USAGE,
                provider=self.provider_name,
                model=request.model,
                usage=usage,
            )

        yield LLMStreamEvent(
            type=LLMStreamEventType.COMPLETED,
            provider=self.provider_name,
            model=request.model,
            finish_reason=finish_reason or "stop",
            usage=usage,
        )
