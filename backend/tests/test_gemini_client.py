from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import errors as genai_errors

from app.integrations.llm.gemini_client import GeminiClient, GeminiError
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
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Hello Gemini"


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

    mock_sdk.aio.models.generate_content = AsyncMock(side_effect=TimeoutError("timed out"))
    with pytest.raises(GeminiError) as timeout_err:
        await client.generate(_sample_request())
    assert timeout_err.value.code == "timeout"
    assert timeout_err.value.retryable is True
