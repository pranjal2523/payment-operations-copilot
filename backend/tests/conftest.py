from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import create_engine_and_sessionmaker, init_db_models
from app.integrations.llm.base import BaseLLMProvider
from app.integrations.llm.providers.bedrock_provider import (
    DiscoveredBedrockModel,
    _infer_vendor,
)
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


class StubBedrockProvider(BaseLLMProvider):
    """Configurable stub Bedrock provider for orchestrator and API tests."""

    provider_name = "bedrock"

    def __init__(
        self,
        *,
        configured: bool = True,
        discovered_models: list[DiscoveredBedrockModel] | None = None,
        response_text_by_model: dict[str, str] | None = None,
        stream_chunks: list[str] | None = None,
        generate_error: Exception | None = None,
        pre_stream_error: Exception | None = None,
        mid_stream_error: Exception | None = None,
    ) -> None:
        self._configured = configured
        self._discovered_models = discovered_models or [
            DiscoveredBedrockModel(
                id="amazon.nova-lite-v1:0",
                vendor="amazon",
                model_name="amazon.nova-lite-v1:0",
                display_name="Amazon · Nova Lite",
                supports_streaming=True,
            ),
            DiscoveredBedrockModel(
                id="qwen.qwen3-32b-v1:0",
                vendor="qwen",
                model_name="qwen.qwen3-32b-v1:0",
                display_name="Qwen · Qwen3 32B",
                supports_streaming=True,
            ),
            DiscoveredBedrockModel(
                id="anthropic.claude-3-5-sonnet-20241022-v2:0",
                vendor="anthropic",
                model_name="anthropic.claude-3-5-sonnet-20241022-v2:0",
                display_name="Anthropic · Claude 3.5 Sonnet v2",
                supports_streaming=True,
            ),
        ]
        self._response_text_by_model = response_text_by_model or {}
        self._stream_chunks = stream_chunks if stream_chunks is not None else ["Hello ", "from ", "Bedrock"]
        self._generate_error = generate_error
        self._pre_stream_error = pre_stream_error
        self._mid_stream_error = mid_stream_error
        self.recorded_requests: list[LLMRequest] = []

    def validate_configuration(self) -> bool:
        return self._configured

    def get_capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(provider=self.provider_name)

    async def list_available_models(self) -> list[DiscoveredBedrockModel]:
        return list(self._discovered_models)

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.recorded_requests.append(request)
        if self._generate_error is not None:
            raise self._generate_error
        vendor = _infer_vendor(request.model, self.provider_name)
        text = self._response_text_by_model.get(request.model, f"Reply from {request.model}")
        return LLMResponse(
            content=text,
            provider=vendor,
            model=request.model,
            finish_reason="end_turn",
            usage=LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15),
            request_id="req-bedrock-1",
        )

    async def stream(self, request: LLMRequest):
        self.recorded_requests.append(request)
        if self._pre_stream_error is not None:
            raise self._pre_stream_error

        vendor = _infer_vendor(request.model, self.provider_name)
        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider=vendor,
            model=request.model,
        )
        for idx, chunk in enumerate(self._stream_chunks):
            yield LLMStreamEvent(
                type=LLMStreamEventType.DELTA,
                text=chunk,
                provider=vendor,
                model=request.model,
            )
            if idx == 0 and self._mid_stream_error is not None:
                raise self._mid_stream_error

        yield LLMStreamEvent(
            type=LLMStreamEventType.COMPLETED,
            provider=vendor,
            model=request.model,
            finish_reason="end_turn",
            usage=LLMUsage(input_tokens=10, output_tokens=6, total_tokens=16),
        )


@pytest.fixture
def base_settings() -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        aws_region="us-east-1",
        aws_access_key_id="test-access-key",
        aws_secret_access_key="test-secret-key",
        bedrock_default_model="",
        bedrock_discover_models=True,
        bedrock_fallback_model="amazon.nova-lite-v1:0",
        llm_failover_enabled=True,
    )


@pytest.fixture
async def test_client(
    base_settings: Settings,
) -> AsyncGenerator[tuple[AsyncClient, StubBedrockProvider, Any], None]:
    app = create_app(settings=base_settings, init_db_on_startup=False)
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    await init_db_models(engine)

    stub = StubBedrockProvider(
        configured=True,
        response_text_by_model={
            "qwen.qwen3-32b-v1:0": "Qwen Bedrock reply",
            "anthropic.claude-3-5-sonnet-20241022-v2:0": "Claude Bedrock reply",
        },
    )
    registry = ProviderRegistry()
    registry.register(stub)

    fake_redis = FakeRedisService(healthy=True)
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.redis_service = fake_redis
    app.state.provider_registry = registry
    app.state.model_registry = ModelRegistry(base_settings, registry)

    from app.core.config import get_settings

    app.dependency_overrides[get_settings] = lambda: base_settings

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, stub, app

    await engine.dispose()
