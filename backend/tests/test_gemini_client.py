from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from app.integrations.llm.gemini_client import (
    GeminiClient,
    GeminiError,
    SearchCall,
    SearchResult,
    parse_search,
)
from app.schemas.llm import LLMMessage, LLMRequest, LLMStreamEventType


def _sample_request(model: str = "gemini-3.5-flash-lite") -> LLMRequest:
    return LLMRequest(
        model=model,
        system_instructions="Be helpful.",
        messages=[LLMMessage(role="user", content="Explain UPI")],
    )


async def test_gemini_client_unconfigured_raises_missing_credentials() -> None:
    client = GeminiClient(api_key="")
    assert client.is_configured() is False

    with pytest.raises(GeminiError) as exc_info:
        await client.generate(_sample_request())
    assert exc_info.value.code == "missing_credentials"
    assert exc_info.value.retryable is False


async def test_gemini_client_generate_and_stream_with_mocked_sdk() -> None:
    mock_sdk = MagicMock()
    mock_sdk.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(
            text="UPI enables instant bank transfers.",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=9,
                candidates_token_count=5,
                total_token_count=14,
            ),
        )
    )

    client = GeminiClient(api_key="gem-test", client=mock_sdk)
    assert client.is_configured() is True

    res = await client.generate(_sample_request())
    assert res.provider == "google"
    assert res.model == "gemini-3.5-flash-lite"
    assert res.content == "UPI enables instant bank transfers."
    assert res.usage is not None and res.usage.total_tokens == 14

    async def fake_stream():
        yield SimpleNamespace(text="Hello ", candidates=[], usage_metadata=None)
        yield SimpleNamespace(
            text="Gemini",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=4,
                candidates_token_count=2,
                total_token_count=6,
            ),
        )

    mock_sdk.aio.models.generate_content_stream = AsyncMock(return_value=fake_stream())
    events = [evt async for evt in client.stream(_sample_request())]
    assert [e.type for e in events] == [
        LLMStreamEventType.STARTED,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.USAGE,
        LLMStreamEventType.COMPLETED,
    ]
    assert (
        "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA)
        == "Hello Gemini"
    )


async def test_gemini_client_error_classification() -> None:
    mock_sdk = MagicMock()
    client = GeminiClient(api_key="gem-test", client=mock_sdk)

    mock_sdk.aio.models.generate_content = AsyncMock(
        side_effect=genai_errors.APIError(429, {"error": {"message": "Rate limit"}})
    )
    with pytest.raises(GeminiError) as rate_err:
        await client.generate(_sample_request())
    assert rate_err.value.code == "rate_limit"
    assert rate_err.value.retryable is True

    mock_sdk.aio.models.generate_content = AsyncMock(
        side_effect=genai_errors.APIError(403, {"error": {"message": "Forbidden"}})
    )
    with pytest.raises(GeminiError) as auth_err:
        await client.generate(_sample_request())
    assert auth_err.value.code == "authentication_error"
    assert auth_err.value.retryable is False

    mock_sdk.aio.models.generate_content = AsyncMock(
        side_effect=TimeoutError("timed out")
    )
    with pytest.raises(GeminiError) as timeout_err:
        await client.generate(_sample_request())
    assert timeout_err.value.code == "timeout"
    assert timeout_err.value.retryable is True


async def test_native_search_round_trip():
    sdk = MagicMock()
    client = GeminiClient("test", client=sdk)
    part = types.Part(
        function_call=types.FunctionCall(
            id="abc", name="search_documents", args={"query": "Explain UPI"}
        ),
        thought_signature=b"opaque",
    )
    first = types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))]
    )
    send = AsyncMock(side_effect=[first, SimpleNamespace(text="See [S1].")])
    sdk.aio.models.generate_content = send
    call = await client.generate(_sample_request(), allow_search=True)
    assert isinstance(call, SearchCall)
    assert call.query == "Explain UPI"
    config = send.await_args.kwargs["config"]
    assert config.tools[0].function_declarations[0].name == "search_documents"
    assert config.automatic_function_calling.disable
    result = await client.generate(
        _sample_request(), result=SearchResult(call, [{"id": "S1"}])
    )
    assert result.content == "See [S1]."
    kwargs = send.await_args.kwargs
    assert kwargs["config"].tools is None
    model, reply = kwargs["contents"][-2:]
    assert model.parts[0].thought_signature == b"opaque"
    assert reply.role == "user"
    response = reply.parts[0].function_response
    assert response.id == "abc" and response.response == {"references": [{"id": "S1"}]}


@pytest.mark.parametrize(
    ("name", "args", "allowed", "copies"),
    [
        ("other", {"query": "a"}, True, 1),
        ("search_documents", {"query": " "}, True, 1),
        ("search_documents", {"query": "q", "extra": 1}, True, 1),
        ("search_documents", {"query": "q"}, False, 1),
        ("search_documents", {"query": "q"}, True, 2),
    ],
)
def test_reject_unexpected_calls(name, args, allowed, copies):
    part = types.Part(function_call=types.FunctionCall(name=name, args=args))
    with pytest.raises(GeminiError, match="Invalid document search"):
        parse_search([part] * copies, allowed)
