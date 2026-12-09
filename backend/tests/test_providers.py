from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import anthropic
import httpx
import openai
import pytest
from google.genai import errors as genai_errors

from app.integrations.llm.base import (
    BaseLLMProvider,
    LLMNonRetryableError,
    LLMRetryableError,
)
from app.integrations.llm.providers.anthropic_provider import AnthropicProvider
from app.integrations.llm.providers.deepseek_provider import DeepSeekProvider
from app.integrations.llm.providers.gemini_provider import GeminiProvider
from app.integrations.llm.providers.openai_provider import OpenAIProvider
from app.schemas.llm import LLMMessage, LLMRequest, LLMStreamEventType


def _sample_request(model: str) -> LLMRequest:
    return LLMRequest(
        model=model,
        system_instructions="Be helpful.",
        messages=[LLMMessage(role="user", content="Explain UPI")],
    )


def _dummy_httpx_response(status_code: int) -> httpx.Response:
    req = httpx.Request("POST", "https://api.example.com/v1/chat")
    return httpx.Response(status_code=status_code, request=req)


async def test_providers_implement_common_interface() -> None:
    providers: list[BaseLLMProvider] = [
        OpenAIProvider(api_key=""),
        AnthropicProvider(api_key=""),
        GeminiProvider(api_key=""),
        DeepSeekProvider(api_key=""),
    ]
    for provider in providers:
        assert isinstance(provider, BaseLLMProvider)
        assert provider.validate_configuration() is False
        caps = provider.get_capabilities()
        assert caps.supports_streaming is True
        with pytest.raises(LLMNonRetryableError) as exc_info:
            await provider.generate(_sample_request("test-model"))
        assert exc_info.value.code == "missing_credentials"


async def test_openai_provider_generate_and_stream_with_mocked_sdk() -> None:
    mock_client = MagicMock()
    mock_client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            id="chatcmpl-123",
            model="gpt-4o-mini",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="UPI is Unified Payments Interface."),
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=8, total_tokens=18),
        )
    )
    provider = OpenAIProvider(api_key="sk-test", client=mock_client)
    assert provider.validate_configuration() is True

    result = await provider.generate(_sample_request("gpt-4o-mini"))
    assert result.provider == "openai"
    assert result.content == "UPI is Unified Payments Interface."
    assert result.usage is not None
    assert result.usage.total_tokens == 18

    async def fake_stream():
        yield SimpleNamespace(
            id="chatcmpl-stream",
            model="gpt-4o-mini",
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            id="chatcmpl-stream",
            model="gpt-4o-mini",
            choices=[SimpleNamespace(delta=SimpleNamespace(content="UPI"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7),
        )

    mock_client.chat.completions.create = AsyncMock(return_value=fake_stream())
    events = [event async for event in provider.stream(_sample_request("gpt-4o-mini"))]
    assert [e.type for e in events] == [
        LLMStreamEventType.STARTED,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.USAGE,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.COMPLETED,
    ]
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Hello UPI"


async def test_openai_provider_error_classification() -> None:
    mock_client = MagicMock()
    provider = OpenAIProvider(api_key="sk-test", client=mock_client)

    mock_client.chat.completions.create = AsyncMock(
        side_effect=openai.RateLimitError(
            "rate limited",
            response=_dummy_httpx_response(429),
            body=None,
        )
    )
    with pytest.raises(LLMRetryableError):
        await provider.generate(_sample_request("gpt-4o-mini"))

    mock_client.chat.completions.create = AsyncMock(
        side_effect=openai.AuthenticationError(
            "invalid key",
            response=_dummy_httpx_response(401),
            body=None,
        )
    )
    with pytest.raises(LLMNonRetryableError):
        await provider.generate(_sample_request("gpt-4o-mini"))


async def test_anthropic_provider_generate_stream_and_errors() -> None:
    mock_client = MagicMock()
    mock_client.messages.create = AsyncMock(
        return_value=SimpleNamespace(
            id="msg-123",
            model="claude-3-5-sonnet-latest",
            content=[SimpleNamespace(type="text", text="Claude response")],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=12, output_tokens=4),
        )
    )
    provider = AnthropicProvider(api_key="ant-test", client=mock_client)
    res = await provider.generate(_sample_request("claude-3-5-sonnet-latest"))
    assert res.provider == "anthropic"
    assert res.content == "Claude response"
    assert res.usage is not None and res.usage.total_tokens == 16

    class FakeAnthropicStream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        @property
        def text_stream(self):
            async def _gen():
                yield "Part 1 "
                yield "Part 2"

            return _gen()

        async def get_final_message(self):
            return SimpleNamespace(
                id="msg-stream",
                model="claude-3-5-sonnet-latest",
                stop_reason="end_turn",
                usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            )

    mock_client.messages.stream = MagicMock(return_value=FakeAnthropicStream())
    events = [event async for event in provider.stream(_sample_request("claude-3-5-sonnet-latest"))]
    assert events[0].type == LLMStreamEventType.STARTED
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Part 1 Part 2"
    assert events[-1].type == LLMStreamEventType.COMPLETED

    mock_client.messages.create = AsyncMock(
        side_effect=anthropic.APITimeoutError(
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        )
    )
    with pytest.raises(LLMRetryableError):
        await provider.generate(_sample_request("claude-3-5-sonnet-latest"))


async def test_gemini_provider_generate_stream_and_errors() -> None:
    mock_client = MagicMock()
    mock_client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(
            text="Gemini response",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=9,
                candidates_token_count=3,
                total_token_count=12,
            ),
        )
    )
    provider = GeminiProvider(api_key="gem-test", client=mock_client)
    res = await provider.generate(_sample_request("gemini-2.5-flash"))
    assert res.provider == "google"
    assert res.content == "Gemini response"
    assert res.usage is not None and res.usage.total_tokens == 12

    async def fake_gem_stream():
        yield SimpleNamespace(
            text="Gem ",
            candidates=[],
            usage_metadata=None,
        )
        yield SimpleNamespace(
            text="stream",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=4,
                candidates_token_count=2,
                total_token_count=6,
            ),
        )

    mock_client.aio.models.generate_content_stream = AsyncMock(return_value=fake_gem_stream())
    events = [event async for event in provider.stream(_sample_request("gemini-2.5-flash"))]
    assert events[0].type == LLMStreamEventType.STARTED
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Gem stream"
    assert events[-1].type == LLMStreamEventType.COMPLETED

    mock_client.aio.models.generate_content = AsyncMock(
        side_effect=genai_errors.APIError(429, {"error": {"message": "Quota exceeded"}})
    )
    with pytest.raises(LLMRetryableError):
        await provider.generate(_sample_request("gemini-2.5-flash"))


async def test_deepseek_provider_generate_stream_and_reasoner_temperature() -> None:
    mock_client = MagicMock()
    mock_client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            id="ds-123",
            model="deepseek-chat",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="DeepSeek UPI analysis"),
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=6, total_tokens=17),
        )
    )
    provider = DeepSeekProvider(api_key="ds-test", client=mock_client)
    assert provider.validate_configuration() is True

    result = await provider.generate(_sample_request("deepseek-chat"))
    assert result.provider == "deepseek"
    assert result.content == "DeepSeek UPI analysis"
    assert mock_client.chat.completions.create.call_args.kwargs["temperature"] == 0.3

    # deepseek-reasoner omits temperature
    await provider.generate(_sample_request("deepseek-reasoner"))
    assert mock_client.chat.completions.create.call_args.kwargs["temperature"] is None

    async def fake_ds_stream():
        yield SimpleNamespace(
            id="ds-stream",
            model="deepseek-chat",
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Deep "), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            id="ds-stream",
            model="deepseek-chat",
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Seek"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=4, completion_tokens=2, total_tokens=6),
        )

    mock_client.chat.completions.create = AsyncMock(return_value=fake_ds_stream())
    events = [event async for event in provider.stream(_sample_request("deepseek-chat"))]
    assert events[0].type == LLMStreamEventType.STARTED
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Deep Seek"
    assert events[-1].type == LLMStreamEventType.COMPLETED

    mock_client.chat.completions.create = AsyncMock(
        side_effect=openai.AuthenticationError(
            "bad key",
            response=_dummy_httpx_response(401),
            body=None,
        )
    )
    with pytest.raises(LLMNonRetryableError) as exc_info:
        await provider.generate(_sample_request("deepseek-chat"))
    assert "DeepSeek" in exc_info.value.message
