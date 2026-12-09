from __future__ import annotations

from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from app.integrations.llm.providers.openai_provider import OpenAIProvider
from app.schemas.llm import LLMRequest, LLMResponse, LLMStreamEvent


class DeepSeekProvider(OpenAIProvider):
    """DeepSeek adapter using DeepSeek's OpenAI-compatible chat completions endpoint."""

    provider_name = "deepseek"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com",
        client: AsyncOpenAI | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            client=client,
            base_url=base_url,
            provider_name="deepseek",
            provider_label="DeepSeek",
        )

    @staticmethod
    def _normalize_request(request: LLMRequest) -> LLMRequest:
        # deepseek-reasoner does not use temperature sampling parameters.
        if request.model == "deepseek-reasoner" and request.temperature is not None:
            return request.model_copy(update={"temperature": None})
        return request

    async def generate(self, request: LLMRequest) -> LLMResponse:
        return await super().generate(self._normalize_request(request))

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        async for event in super().stream(self._normalize_request(request)):
            yield event
