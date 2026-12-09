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
from tests.conftest import StubLLMProvider


def _build_services(
    settings: Settings,
    stubs: dict[str, StubLLMProvider],
) -> tuple[ModelRegistry, ModelSelectionService, LLMOrchestrator]:
    registry = ProviderRegistry()
    for stub in stubs.values():
        registry.register(stub)
    model_registry = ModelRegistry(settings, registry)
    selection = ModelSelectionService(model_registry)
    failover = FailoverService(settings, model_registry)
    orchestrator = LLMOrchestrator(registry, failover)
    return model_registry, selection, orchestrator


def _req(model: str = "gpt-4o-mini") -> LLMRequest:
    return LLMRequest(model=model, messages=[LLMMessage(role="user", content="Hi")])


def test_model_registry_and_selection_with_missing_keys(base_settings: Settings) -> None:
    stubs = {
        "openai": StubLLMProvider("openai", configured=True),
        "anthropic": StubLLMProvider("anthropic", configured=False),
        "google": StubLLMProvider("google", configured=False),
    }
    model_registry, selection, _ = _build_services(base_settings, stubs)
    models = {m.provider: m for m in model_registry.list_models()}

    assert models["openai"].available is True
    assert models["openai"].is_default is True
    assert models["anthropic"].available is False
    assert models["google"].available is False

    assert selection.resolve_model(None).id == "openai:gpt-4o-mini"

    with pytest.raises(BadRequestError):
        selection.resolve_model("unknown:model")

    with pytest.raises(ServiceUnavailableError):
        selection.resolve_model("anthropic:claude-3-5-sonnet-latest")


async def test_failover_on_retryable_generate_error(base_settings: Settings) -> None:
    stubs = {
        "openai": StubLLMProvider(
            "openai",
            configured=True,
            generate_error=LLMRetryableError("rate limit", provider="openai", code="rate_limit"),
        ),
        "anthropic": StubLLMProvider("anthropic", configured=True, response_text="Fallback Claude"),
        "google": StubLLMProvider("google", configured=False),
    }
    _, selection, orchestrator = _build_services(base_settings, stubs)
    primary = selection.resolve_model("openai:gpt-4o-mini")

    result = await orchestrator.generate(primary, _req())
    assert result.response.content == "Fallback Claude"
    assert result.response.provider == "anthropic"
    assert result.failover_used is True
    assert result.failover_reason is not None


async def test_no_failover_on_non_retryable_error(base_settings: Settings) -> None:
    stubs = {
        "openai": StubLLMProvider(
            "openai",
            configured=True,
            generate_error=LLMNonRetryableError("bad auth", provider="openai", code="authentication_error"),
        ),
        "anthropic": StubLLMProvider("anthropic", configured=True),
        "google": StubLLMProvider("google", configured=False),
    }
    _, selection, orchestrator = _build_services(base_settings, stubs)
    primary = selection.resolve_model("openai:gpt-4o-mini")

    with pytest.raises(ServiceUnavailableError):
        await orchestrator.generate(primary, _req())
    assert len(stubs["anthropic"].recorded_requests) == 0


async def test_no_failover_when_disabled(base_settings: Settings) -> None:
    settings = base_settings.model_copy(update={"llm_failover_enabled": False})
    stubs = {
        "openai": StubLLMProvider(
            "openai",
            configured=True,
            generate_error=LLMRetryableError("timeout", provider="openai", code="timeout"),
        ),
        "anthropic": StubLLMProvider("anthropic", configured=True),
        "google": StubLLMProvider("google", configured=False),
    }
    _, selection, orchestrator = _build_services(settings, stubs)
    primary = selection.resolve_model("openai:gpt-4o-mini")

    with pytest.raises(ServiceUnavailableError):
        await orchestrator.generate(primary, _req())
    assert len(stubs["anthropic"].recorded_requests) == 0


async def test_pre_stream_failover_succeeds_without_duplicating_text(base_settings: Settings) -> None:
    stubs = {
        "openai": StubLLMProvider(
            "openai",
            configured=True,
            pre_stream_error=LLMRetryableError("503 outage", provider="openai", code="server_error"),
        ),
        "anthropic": StubLLMProvider(
            "anthropic",
            configured=True,
            stream_chunks=["Claude ", "streamed ", "ok"],
        ),
        "google": StubLLMProvider("google", configured=False),
    }
    _, selection, orchestrator = _build_services(base_settings, stubs)
    primary = selection.resolve_model("openai:gpt-4o-mini")

    chunks = [chunk async for chunk in orchestrator.stream(primary, _req())]
    deltas = [c.event.text for c in chunks if c.event.type == LLMStreamEventType.DELTA]
    assert "".join(deltas) == "Claude streamed ok"
    assert chunks[-1].event.type == LLMStreamEventType.COMPLETED
    assert chunks[-1].failover_used is True
    assert chunks[-1].actual_model_id == "anthropic:claude-3-5-sonnet-latest"


async def test_mid_stream_error_does_not_failover_or_duplicate(base_settings: Settings) -> None:
    stubs = {
        "openai": StubLLMProvider(
            "openai",
            configured=True,
            stream_chunks=["Partial ", "ignored"],
            mid_stream_error=LLMRetryableError("socket drop", provider="openai", code="connection_error"),
        ),
        "anthropic": StubLLMProvider("anthropic", configured=True, stream_chunks=["Should not run"]),
        "google": StubLLMProvider("google", configured=False),
    }
    _, selection, orchestrator = _build_services(base_settings, stubs)
    primary = selection.resolve_model("openai:gpt-4o-mini")

    chunks = [chunk async for chunk in orchestrator.stream(primary, _req())]
    assert [c.event.type for c in chunks] == [
        LLMStreamEventType.STARTED,
        LLMStreamEventType.DELTA,
        LLMStreamEventType.ERROR,
    ]
    assert chunks[-1].event.error_code == "connection_error"
    assert len(stubs["anthropic"].recorded_requests) == 0
