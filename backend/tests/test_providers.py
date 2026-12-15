from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from app.integrations.llm.base import (
    BaseLLMProvider,
    LLMNonRetryableError,
    LLMRetryableError,
)
from app.integrations.llm.providers.bedrock_provider import BedrockProvider
from app.schemas.llm import LLMMessage, LLMRequest, LLMStreamEventType


def _sample_request(model: str = "qwen.qwen3-32b-v1:0") -> LLMRequest:
    return LLMRequest(
        model=model,
        system_instructions="Be helpful.",
        messages=[LLMMessage(role="user", content="Explain UPI")],
    )


def _client_error(code: str, message: str, status_code: int) -> ClientError:
    return ClientError(
        error_response={
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": status_code},
        },
        operation_name="Converse",
    )


async def test_bedrock_provider_unconfigured_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for env_key in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_PROFILE",
        "AWS_SHARED_CREDENTIALS_FILE",
    ):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setattr("boto3.Session.get_credentials", lambda self: None)

    provider = BedrockProvider(region_name="us-east-1")
    assert isinstance(provider, BaseLLMProvider)
    assert provider.validate_configuration() is False
    assert provider.get_capabilities().supports_streaming is True

    with pytest.raises(LLMNonRetryableError) as exc_info:
        await provider.generate(_sample_request())
    assert exc_info.value.code == "missing_credentials"


async def test_bedrock_provider_generate_and_converse_role_merging() -> None:
    mock_runtime = MagicMock()
    mock_runtime.converse.return_value = {
        "output": {"message": {"role": "assistant", "content": [{"text": "UPI is instant."}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 12, "outputTokens": 4, "totalTokens": 16},
        "ResponseMetadata": {"RequestId": "req-123"},
    }
    provider = BedrockProvider(region_name="us-east-1", runtime_client=mock_runtime)
    assert provider.validate_configuration() is True

    req = LLMRequest(
        model="qwen.qwen3-32b-v1:0",
        system_instructions="System prompt",
        messages=[
            LLMMessage(role="user", content="First question"),
            LLMMessage(role="user", content="Retry question"),
        ],
    )
    res = await provider.generate(req)
    assert res.provider == "qwen"
    assert res.content == "UPI is instant."
    assert res.usage is not None and res.usage.total_tokens == 16

    sent_kwargs = mock_runtime.converse.call_args.kwargs
    assert sent_kwargs["modelId"] == "qwen.qwen3-32b-v1:0"
    assert sent_kwargs["system"] == [{"text": "System prompt"}]
    # Consecutive user turns merged for Bedrock Converse alternation rules
    assert len(sent_kwargs["messages"]) == 1
    assert len(sent_kwargs["messages"][0]["content"]) == 2


async def test_bedrock_provider_stream_with_mocked_converse_stream() -> None:
    mock_runtime = MagicMock()
    mock_runtime.converse_stream.return_value = {
        "ResponseMetadata": {"RequestId": "req-stream-1"},
        "stream": iter(
            [
                {"messageStart": {"role": "assistant"}},
                {"contentBlockDelta": {"delta": {"text": "Hello "}}},
                {"contentBlockDelta": {"delta": {"text": "Qwen"}}},
                {"messageStop": {"stopReason": "end_turn"}},
                {"metadata": {"usage": {"inputTokens": 8, "outputTokens": 2, "totalTokens": 10}}},
            ]
        ),
    }

    provider = BedrockProvider(region_name="us-east-1", runtime_client=mock_runtime)
    events = [event async for event in provider.stream(_sample_request())]
    assert [e.type for e in events] == [
        LLMStreamEventType.STARTED,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.USAGE,
        LLMStreamEventType.COMPLETED,
    ]
    assert "".join(e.text or "" for e in events if e.type == LLMStreamEventType.DELTA) == "Hello Qwen"
    assert events[-1].finish_reason == "end_turn"


async def test_bedrock_provider_error_classification() -> None:
    mock_runtime = MagicMock()
    provider = BedrockProvider(region_name="us-east-1", runtime_client=mock_runtime)

    mock_runtime.converse.side_effect = _client_error("ThrottlingException", "Too fast", 429)
    with pytest.raises(LLMRetryableError):
        await provider.generate(_sample_request())

    mock_runtime.converse.side_effect = ReadTimeoutError(endpoint_url="https://bedrock-runtime.us-east-1.amazonaws.com")
    with pytest.raises(LLMRetryableError):
        await provider.generate(_sample_request())

    mock_runtime.converse.side_effect = _client_error("AccessDeniedException", "Not authorized", 403)
    with pytest.raises(LLMNonRetryableError):
        await provider.generate(_sample_request())

    mock_runtime.converse.side_effect = _client_error("ValidationException", "Bad input", 400)
    with pytest.raises(LLMNonRetryableError):
        await provider.generate(_sample_request())


async def test_bedrock_provider_model_discovery_sorts_qwen_first() -> None:
    mock_control = MagicMock()
    mock_control.list_foundation_models.return_value = {
        "modelSummaries": [
            {
                "modelId": "amazon.nova-lite-v1:0",
                "modelName": "Nova Lite",
                "providerName": "Amazon",
                "inferenceTypesSupported": ["ON_DEMAND"],
                "responseStreamingSupported": True,
                "modelLifecycle": {"status": "ACTIVE"},
            },
            {
                "modelId": "qwen.qwen3-32b-v1:0",
                "modelName": "Qwen3 32B (Dense)",
                "providerName": "Qwen",
                "inferenceTypesSupported": ["ON_DEMAND"],
                "responseStreamingSupported": True,
                "modelLifecycle": {"status": "ACTIVE"},
            },
            {
                "modelId": "legacy.old-model:0",
                "modelName": "Old Model",
                "providerName": "Legacy",
                "inferenceTypesSupported": ["ON_DEMAND"],
                "responseStreamingSupported": False,
                "modelLifecycle": {"status": "LEGACY"},
            },
            {
                "modelId": "provisioned.only:0",
                "modelName": "Provisioned Only",
                "providerName": "Meta",
                "inferenceTypesSupported": ["PROVISIONED"],
                "responseStreamingSupported": True,
                "modelLifecycle": {"status": "ACTIVE"},
            },
        ]
    }
    mock_control.list_inference_profiles.return_value = {
        "inferenceProfileSummaries": [
            {
                "inferenceProfileId": "us.anthropic.claude-3-5-sonnet-20241022-v2:0",
                "inferenceProfileName": "US Claude 3.5 Sonnet v2",
                "status": "ACTIVE",
            }
        ]
    }

    provider = BedrockProvider(
        region_name="us-east-1",
        runtime_client=MagicMock(),
        control_client=mock_control,
    )
    models = await provider.list_available_models()
    assert [m.id for m in models] == [
        "qwen.qwen3-32b-v1:0",
        "amazon.nova-lite-v1:0",
        "us.anthropic.claude-3-5-sonnet-20241022-v2:0",
    ]
    assert models[0].vendor == "qwen"
