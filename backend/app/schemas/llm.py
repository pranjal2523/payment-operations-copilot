from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class LLMMessage(BaseModel):
    """Application-owned normalized chat message for LLM invocations."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMUsage(BaseModel):
    """Normalized token usage metrics."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMCapabilities(BaseModel):
    """Capabilities reported by an LLM provider adapter."""

    provider: str
    supports_streaming: bool = True
    supports_system_prompt: bool = True
    supports_usage_in_stream: bool = True


class LLMRequest(BaseModel):
    """Normalized request sent from orchestrator to any LLM provider adapter."""

    model: str
    system_instructions: str | None = None
    messages: list[LLMMessage]
    temperature: float | None = Field(default=0.3, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=2048, ge=1)
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    """Normalized non-streaming response returned by a provider adapter."""

    content: str
    provider: str
    model: str
    finish_reason: str | None = None
    usage: LLMUsage | None = None
    request_id: str | None = None


class LLMStreamEventType(StrEnum):
    """Normalized stream event types emitted by provider adapters."""

    STARTED = "started"
    DELTA = "delta"
    USAGE = "usage"
    COMPLETED = "completed"
    ERROR = "error"


class LLMStreamEvent(BaseModel):
    """Normalized streaming event yielded by provider adapters."""

    type: LLMStreamEventType
    text: str | None = None
    provider: str | None = None
    model: str | None = None
    finish_reason: str | None = None
    usage: LLMUsage | None = None
    request_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
