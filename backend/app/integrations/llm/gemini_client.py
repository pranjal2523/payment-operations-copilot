from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from app.schemas.llm import (
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)


class GeminiError(Exception):
    """Normalized exception raised by GeminiClient."""

    def __init__(
        self, message: str, *, code: str = "gemini_error", retryable: bool = False
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable


SEARCH_TOOL = genai_types.Tool(
    function_declarations=[
        genai_types.FunctionDeclaration(
            name="search_documents",
            description="Search the indexed P-Pay manuals, policies, directory, onboarding, API and error codes for evidence.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Copy the full current user question verbatim, including identifiers and counts.",
                    }
                },
                "required": ["query"],
            },
        )
    ]
)


@dataclass(frozen=True)
class SearchCall:
    query: str
    model_turn: genai_types.Content
    call_id: str | None = None


@dataclass(frozen=True)
class SearchResult:
    call: SearchCall
    references: list[dict]

    def response_turn(self) -> genai_types.Content:
        response = genai_types.FunctionResponse(
            name="search_documents",
            id=self.call.call_id,
            response={"references": self.references},
        )
        return genai_types.Content(
            role="user", parts=[genai_types.Part(function_response=response)]
        )


def parse_search(parts: list[genai_types.Part], allowed: bool) -> SearchCall | None:
    calls = [part.function_call for part in parts if part.function_call is not None]
    if not calls:
        return None
    call = calls[0]
    args = call.args or {}
    query = args.get("query")
    if (
        not allowed
        or len(calls) != 1
        or call.name != "search_documents"
        or set(args) != {"query"}
        or not isinstance(query, str)
        or not query.strip()
        or len(query) > 32000
        or call.will_continue
        or call.partial_args
    ):
        raise GeminiError("Invalid document search request.", code="invalid_tool_call")
    # Replay the actual model parts, including opaque Gemini thought signatures.
    return SearchCall(query, genai_types.Content(role="model", parts=parts), call.id)


class GeminiClient:
    """Async Google Gemini client backed by the official google-genai SDK."""

    provider_name = "google"

    def __init__(self, api_key: str, client: Any | None = None) -> None:
        self._api_key = api_key.strip()
        self._client = client

    def is_configured(self) -> bool:
        return self._client is not None or bool(self._api_key)

    def _get_client(self) -> Any:
        if not self.is_configured():
            raise GeminiError(
                "Google Gemini API key is not configured.",
                code="missing_credentials",
                retryable=False,
            )
        if self._client is not None:
            return self._client
        return genai.Client(api_key=self._api_key)

    @staticmethod
    def _build_contents(
        request: LLMRequest, result: SearchResult | None = None
    ) -> list[genai_types.Content]:
        contents: list[genai_types.Content] = []
        for msg in request.messages:
            if not msg.content:
                continue
            role = "model" if msg.role == "assistant" else "user"
            contents.append(
                genai_types.Content(
                    role=role,
                    parts=[genai_types.Part.from_text(text=msg.content)],
                )
            )
        if result is not None:
            contents.extend([result.call.model_turn, result.response_turn()])
        return contents

    @staticmethod
    def _build_config(
        request: LLMRequest, allow_search: bool = False
    ) -> genai_types.GenerateContentConfig:
        return genai_types.GenerateContentConfig(
            tools=[SEARCH_TOOL] if allow_search else None,
            automatic_function_calling=genai_types.AutomaticFunctionCallingConfig(
                disable=True
            )
            if allow_search
            else None,
            system_instruction=request.system_instructions,
            temperature=request.temperature,
            response_mime_type="application/json" if request.json_output else None,
            max_output_tokens=request.max_output_tokens,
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
        if reason and str(reason).upper().endswith(
            ("MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL")
        ):
            raise GeminiError(
                "Gemini could not complete the tool request.", code="invalid_tool_call"
            )
        return str(reason).lower() if reason is not None else None

    @staticmethod
    def _translate_error(exc: Exception) -> GeminiError:
        if isinstance(exc, GeminiError):
            return exc
        if isinstance(exc, TimeoutError):
            return GeminiError(
                "Google Gemini request timed out.",
                code="timeout",
                retryable=True,
            )
        if isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None) or 500
            if code in (401, 403):
                return GeminiError(
                    "Google Gemini authentication or permission failed.",
                    code="authentication_error",
                    retryable=False,
                )
            if code in (400, 404):
                return GeminiError(
                    f"Google Gemini rejected the request (HTTP {code}): {exc}",
                    code="invalid_request",
                    retryable=False,
                )
            if code == 429:
                return GeminiError(
                    "Google Gemini rate limit reached.",
                    code="rate_limit",
                    retryable=True,
                )
            if code >= 500:
                return GeminiError(
                    f"Google Gemini temporary server error (HTTP {code}).",
                    code="server_error",
                    retryable=True,
                )
            return GeminiError(
                f"Google Gemini request failed (HTTP {code}).",
                code="invalid_request",
                retryable=False,
            )
        return GeminiError(
            "Unexpected Google Gemini communication failure.",
            code="gemini_error",
            retryable=True,
        )

    async def generate(
        self,
        request: LLMRequest,
        *,
        allow_search: bool = False,
        result: SearchResult | None = None,
    ) -> LLMResponse | SearchCall:
        client = self._get_client()
        try:
            response = await client.aio.models.generate_content(
                model=request.model,
                contents=self._build_contents(request, result),
                config=self._build_config(request, allow_search),
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

        candidates = getattr(response, "candidates", None) or []
        content = getattr(candidates[0], "content", None) if candidates else None
        if call := parse_search(getattr(content, "parts", None) or [], allow_search):
            return call
        return LLMResponse(
            content=getattr(response, "text", None) or "",
            provider=self.provider_name,
            model=request.model,
            finish_reason=self._extract_finish_reason(response) or "stop",
            usage=self._extract_usage(getattr(response, "usage_metadata", None)),
        )

    async def stream(
        self,
        request: LLMRequest,
        *,
        allow_search: bool = False,
        result: SearchResult | None = None,
    ) -> AsyncIterator[LLMStreamEvent | SearchCall]:
        client = self._get_client()
        try:
            stream = await client.aio.models.generate_content_stream(
                model=request.model,
                contents=self._build_contents(request, result),
                config=self._build_config(request, allow_search),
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

        model_parts = []
        try:
            async for chunk in stream:
                chunk_usage = self._extract_usage(
                    getattr(chunk, "usage_metadata", None)
                )
                if chunk_usage is not None:
                    usage = chunk_usage
                chunk_finish = self._extract_finish_reason(chunk)
                if chunk_finish is not None:
                    finish_reason = chunk_finish
                candidates = getattr(chunk, "candidates", None) or []
                content = (
                    getattr(candidates[0], "content", None) if candidates else None
                )
                parts = getattr(content, "parts", None) or []
                if allow_search or any(part.function_call for part in parts):
                    model_parts.extend(parts)
                text = (
                    "".join(p.text for p in parts if p.text and not p.thought)
                    if parts
                    else getattr(chunk, "text", None)
                )
                if text:
                    yield LLMStreamEvent(
                        type=LLMStreamEventType.DELTA,
                        text=text,
                        provider=self.provider_name,
                        model=request.model,
                    )
        except GeminiError:
            raise
        except Exception as exc:
            raise self._translate_error(exc) from exc

        if call := parse_search(model_parts, allow_search):
            yield call
            return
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
