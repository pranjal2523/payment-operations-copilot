from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.exceptions import BadRequestError, ServiceUnavailableError
from app.integrations.llm.base import LLMNonRetryableError, LLMRetryableError
from app.integrations.llm.registry import ProviderRegistry
from app.schemas.llm import LLMMessage, LLMRequest, LLMStreamEventType
from app.services.failover_service import FailoverService
from app.services.llm_orchestrator import LLMOrchestrator
from app.services.model_registry import ModelRegistry
from app.services.model_selection_service import ModelSelectionService
from tests.conftest import StubBedrockProvider


def _build_services(
    settings: Settings,
    stub: StubBedrockProvider,
) -> tuple[ModelRegistry, ModelSelectionService, LLMOrchestrator]:
    registry = ProviderRegistry()
    registry.register(stub)
    model_registry = ModelRegistry(settings, registry)
    selection = ModelSelectionService(model_registry)
    failover = FailoverService(settings, model_registry)
    orchestrator = LLMOrchestrator(registry, failover)
    return model_registry, selection, orchestrator


def _req(model: str = "qwen.qwen3-32b-v1:0") -> LLMRequest:
    return LLMRequest(model=model, messages=[LLMMessage(role="user", content="Hi")])


async def test_model_registry_selects_qwen_by_default_and_handles_missing_creds(
    base_settings: Settings,
) -> None:
    # Unconfigured credentials -> available=False, Qwen still default
    unconfigured_stub = StubBedrockProvider(configured=False)
    model_registry, selection, _ = _build_services(base_settings, unconfigured_stub)
    models = await model_registry.list_models_async()
    default_models = [m for m in models if m.is_default]
    assert len(default_models) == 1
    assert "qwen" in default_models[0].id.lower()
    assert all(m.available is False for m in models)

    with pytest.raises(ServiceUnavailableError):
        await selection.resolve_model_async(None)

    # Configured credentials -> discovers models and defaults to Qwen even if listed second
    configured_stub = StubBedrockProvider(configured=True)
    model_registry, selection, _ = _build_services(base_settings, configured_stub)
    discovered = await model_registry.list_models_async()
    defaults = [m for m in discovered if m.is_default]
    assert len(defaults) == 1
    assert defaults[0].id == "qwen.qwen3-32b-v1:0"
    assert (await selection.resolve_model_async(None)).id == "qwen.qwen3-32b-v1:0"

    with pytest.raises(BadRequestError):
        await selection.resolve_model_async("unknown.bedrock-model")


async def test_failover_on_retryable_generate_error(base_settings: Settings) -> None:
    stub = StubBedrockProvider(
        configured=True,
        generate_error=LLMRetryableError("throttled", provider="bedrock", code="rate_limit"),
    )
    _, selection, orchestrator = _build_services(base_settings, stub)
    primary = await selection.resolve_model_async("qwen.qwen3-32b-v1:0")

    # Both primary and fallback raise same stub error unless fallback succeeds
    with pytest.raises(ServiceUnavailableError):
        await orchestrator.generate(primary, _req())
    # Tried primary + configured fallback (2 calls)
    assert [r.model for r in stub.recorded_requests] == [
        "qwen.qwen3-32b-v1:0",
        "amazon.nova-lite-v1:0",
    ]


async def test_no_failover_on_non_retryable_error(base_settings: Settings) -> None:
    stub = StubBedrockProvider(
        configured=True,
        generate_error=LLMNonRetryableError("access denied", provider="bedrock", code="authentication_error"),
    )
    _, selection, orchestrator = _build_services(base_settings, stub)
    primary = await selection.resolve_model_async("qwen.qwen3-32b-v1:0")

    with pytest.raises(ServiceUnavailableError):
        await orchestrator.generate(primary, _req())
    assert len(stub.recorded_requests) == 1


async def test_no_failover_when_disabled(base_settings: Settings) -> None:
    settings = base_settings.model_copy(update={"llm_failover_enabled": False})
    stub = StubBedrockProvider(
        configured=True,
        generate_error=LLMRetryableError("timeout", provider="bedrock", code="timeout"),
    )
    _, selection, orchestrator = _build_services(settings, stub)
    primary = await selection.resolve_model_async("qwen.qwen3-32b-v1:0")

    with pytest.raises(ServiceUnavailableError):
        await orchestrator.generate(primary, _req())
    assert len(stub.recorded_requests) == 1


async def test_mid_stream_error_does_not_failover_or_duplicate(base_settings: Settings) -> None:
    stub = StubBedrockProvider(
        configured=True,
        stream_chunks=["Partial ", "ignored"],
        mid_stream_error=LLMRetryableError("socket drop", provider="bedrock", code="connection_error"),
    )
    _, selection, orchestrator = _build_services(base_settings, stub)
    primary = await selection.resolve_model_async("qwen.qwen3-32b-v1:0")

    chunks = [chunk async for chunk in orchestrator.stream(primary, _req())]
    assert [c.event.type for c in chunks] == [
        LLMStreamEventType.STARTED,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.ERROR,
    ]
    assert chunks[-1].event.error_code == "connection_error"
    assert len(stub.recorded_requests) == 1
