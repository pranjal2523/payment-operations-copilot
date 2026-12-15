from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from app.schemas.llm import LLMCapabilities, LLMRequest, LLMResponse, LLMStreamEvent


class LLMProviderError(Exception):
    """Normalized exception raised by LLM provider adapters."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        code: str = "provider_error",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.code = code
        self.retryable = retryable


class LLMRetryableError(LLMProviderError):
    """Transient failure eligible for automatic failover before content streams."""

    def __init__(self, message: str, *, provider: str, code: str = "retryable_error") -> None:
        super().__init__(message, provider=provider, code=code, retryable=True)


class LLMNonRetryableError(LLMProviderError):
    """Client, auth, or policy error that must never trigger failover."""

    def __init__(self, message: str, *, provider: str, code: str = "non_retryable_error") -> None:
        super().__init__(message, provider=provider, code=code, retryable=False)


class BaseLLMProvider(ABC):
    """Provider-agnostic interface implemented by every LLM adapter."""

    provider_name: str

    @abstractmethod
    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a complete non-streaming response."""

    @abstractmethod
    def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        """Yield normalized streaming events asynchronously."""

    @abstractmethod
    def validate_configuration(self) -> bool:
        """Return True if credentials and configuration are valid for use."""

    @abstractmethod
    def get_capabilities(self) -> LLMCapabilities:
        """Return static capability flags for this provider."""

    async def list_available_models(self) -> list[Any]:
        """Optional hook for providers supporting dynamic model discovery."""
        return []
