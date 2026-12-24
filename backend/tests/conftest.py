from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock

import pytest
from google.genai import types
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import create_engine_and_sessionmaker, init_db_models
from app.integrations.llm.gemini_client import GeminiClient, GeminiError, SearchCall
from app.main import create_app
from app.schemas.llm import (
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)


class FakeRedisService:
    """In-memory test double for RedisService."""

    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return self.healthy


class StubGeminiClient(GeminiClient):
    """Configurable stub GeminiClient for API tests."""

    def __init__(
        self,
        *,
        configured: bool = True,
        search: bool = False,
        response_text: str = "Gemini reply",
        stream_chunks: list[str] | None = None,
        generate_error: GeminiError | None = None,
        stream_error: GeminiError | None = None,
    ) -> None:
        super().__init__(api_key="test-gemini-key" if configured else "")
        self.search = search
        self.results = []
        self._configured = configured
        self._response_text = response_text
        self._stream_chunks = (
            stream_chunks
            if stream_chunks is not None
            else ["Hello ", "from ", "Gemini"]
        )
        self._generate_error = generate_error
        self._stream_error = stream_error
        self.recorded_requests: list[LLMRequest] = []

    def is_configured(self) -> bool:
        return self._configured

    async def generate(
        self, request: LLMRequest, *, allow_search=False, result=None
    ) -> LLMResponse | SearchCall:
        if self.search and allow_search:
            return SearchCall(request.messages[-1].content, types.Content(role="model"))
        if result:
            self.results.append(result)
        self.recorded_requests.append(request)
        if self._generate_error is not None:
            raise self._generate_error
        return LLMResponse(
            content=self._response_text,
            provider="google",
            model=request.model,
            finish_reason="stop",
            usage=LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15),
        )

    async def stream(self, request: LLMRequest, *, allow_search=False, result=None):
        if self.search and allow_search:
            yield LLMStreamEvent(type=LLMStreamEventType.STARTED, model=request.model)
            yield SearchCall(request.messages[-1].content, types.Content(role="model"))
            return
        if result:
            self.results.append(result)
        self.recorded_requests.append(request)
        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider="google",
            model=request.model,
        )
        for idx, chunk in enumerate(self._stream_chunks):
            yield LLMStreamEvent(
                type=LLMStreamEventType.DELTA,
                text=chunk,
                provider="google",
                model=request.model,
            )
            if idx == 0 and self._stream_error is not None:
                raise self._stream_error

        yield LLMStreamEvent(
            type=LLMStreamEventType.COMPLETED,
            provider="google",
            model=request.model,
            finish_reason="stop",
            usage=LLMUsage(input_tokens=10, output_tokens=6, total_tokens=16),
        )


@pytest.fixture
def base_settings() -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        google_api_key="test-gemini-key",
        google_model="gemini-3.5-flash-lite",
    )


@pytest.fixture
async def test_client(
    base_settings: Settings,
) -> AsyncGenerator[tuple[AsyncClient, StubGeminiClient, Any], None]:
    app = create_app(settings=base_settings, init_db_on_startup=False)
    engine, session_factory = create_engine_and_sessionmaker(
        "sqlite+aiosqlite:///:memory:"
    )
    await init_db_models(engine)

    stub = StubGeminiClient(configured=True, response_text="Gemini UPI explanation")
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.redis_service = FakeRedisService(healthy=True)
    app.state.gemini_client = stub
    app.state.knowledge_base = AsyncMock()
    app.state.knowledge_base.search.return_value = []

    from app.core.config import get_settings

    app.dependency_overrides[get_settings] = lambda: base_settings

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, stub, app

    await engine.dispose()
