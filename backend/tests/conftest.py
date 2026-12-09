from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import create_engine_and_sessionmaker, init_db_models
from app.integrations.llm.base import BaseLLMProvider
from app.integrations.llm.registry import ProviderRegistry
from app.main import create_app
from app.schemas.llm import (
    LLMCapabilities,
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)
from app.services.model_registry import ModelRegistry


class FakeRedisService:
    """In-memory test double for RedisService."""

    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.store: dict[str, str] = {}

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return self.healthy

    async def get_value(self, key: str) -> str | None:
        return self.store.get(key)

    async def set_value(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        self.store[key] = str(value)


class StubLLMProvider(BaseLLMProvider):
    """Configurable stub provider for orchestrator and API tests."""

    def __init__(
        self,
        provider_name: str,
        *,
        configured: bool = True,
        response_text: str = "Stubbed response",
        stream_chunks: list[str] | None = None,
        generate_error: Exception | None = None,
        pre_stream_error: Exception | None = None,
        mid_stream_error: Exception | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._configured = configured
        self._response_text = response_text
        self._stream_chunks = stream_chunks if stream_chunks is not None else ["Hello ", "from ", provider_name]
        self._generate_error = generate_error
        self._pre_stream_error = pre_stream_error
        self._mid_stream_error = mid_stream_error
        self.recorded_requests: list[LLMRequest] = []

    def validate_configuration(self) -> bool:
        return self._configured

    def get_capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(provider=self.provider_name)

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.recorded_requests.append(request)
        if self._generate_error is not None:
            raise self._generate_error
        return LLMResponse(
            content=self._response_text,
            provider=self.provider_name,
            model=request.model,
            finish_reason="stop",
            usage=LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15),
            request_id=f"req-{self.provider_name}",
        )

    async def stream(self, request: LLMRequest):
        self.recorded_requests.append(request)
        if self._pre_stream_error is not None:
            raise self._pre_stream_error

        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider=self.provider_name,
            model=request.model,
        )
        for idx, chunk in enumerate(self._stream_chunks):
            yield LLMStreamEvent(
                type=LLMStreamEventType.DELTA,
                text=chunk,
                provider=self.provider_name,
                model=request.model,
            )
            if idx == 0 and self._mid_stream_error is not None:
                raise self._mid_stream_error

        yield LLMStreamEvent(
            type=LLMStreamEventType.COMPLETED,
            provider=self.provider_name,
            model=request.model,
            finish_reason="stop",
            usage=LLMUsage(input_tokens=10, output_tokens=6, total_tokens=16),
        )


@pytest.fixture
def base_settings() -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        openai_api_key="test-openai-key",
        anthropic_api_key="test-anthropic-key",
        google_api_key="",
        deepseek_api_key="",
        default_llm_provider="openai",
        default_llm_model="openai:gpt-4o-mini",
        openai_model="gpt-4o-mini",
        anthropic_model="claude-3-5-sonnet-latest",
        google_model="gemini-2.5-flash",
        deepseek_model="deepseek-chat",
        deepseek_models=["deepseek-chat", "deepseek-reasoner"],
        llm_failover_enabled=True,
        llm_failover_order=["openai", "anthropic", "google", "deepseek"],
    )


@pytest.fixture
async def test_client(
    base_settings: Settings,
) -> AsyncGenerator[tuple[AsyncClient, dict[str, StubLLMProvider], Any], None]:
    app = create_app(settings=base_settings, init_db_on_startup=False)
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    await init_db_models(engine)

    stubs = {
        "openai": StubLLMProvider("openai", configured=True, response_text="OpenAI reply"),
        "anthropic": StubLLMProvider("anthropic", configured=True, response_text="Claude reply"),
        "google": StubLLMProvider("google", configured=False, response_text="Gemini reply"),
        "deepseek": StubLLMProvider("deepseek", configured=False, response_text="DeepSeek reply"),
    }
    registry = ProviderRegistry()
    for stub in stubs.values():
        registry.register(stub)

    fake_redis = FakeRedisService(healthy=True)
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.redis_service = fake_redis
    app.state.provider_registry = registry
    app.state.model_registry = ModelRegistry(base_settings, registry)

    # Override cached get_settings so test settings are injected everywhere
    from app.core.config import get_settings

    app.dependency_overrides[get_settings] = lambda: base_settings

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, stubs, app

    await engine.dispose()
