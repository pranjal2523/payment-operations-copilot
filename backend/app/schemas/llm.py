from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class LLMMessage(BaseModel):
    """Normalized chat message passed to Gemini."""

    role: Literal["user", "assistant"]
    content: str


class LLMUsage(BaseModel):
    """Token usage metrics returned by Gemini."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMRequest(BaseModel):
    """Normalized Gemini generation request."""

    model: str
    system_instructions: str | None = None
    messages: list[LLMMessage]
    temperature: float | None = Field(default=0.3, ge=0.0, le=2.0)
    json_output: bool = False
    max_output_tokens: int | None = Field(default=2048, ge=1)


class LLMResponse(BaseModel):
    """Normalized non-streaming Gemini response."""

    content: str
    provider: str = "google"
    model: str
    finish_reason: str | None = None
    usage: LLMUsage | None = None


class LLMStreamEventType(StrEnum):
    """Stream event types emitted by GeminiClient."""

    STARTED = "started"
    DELTA = "delta"
    USAGE = "usage"
    COMPLETED = "completed"


class LLMStreamEvent(BaseModel):
    """Normalized streaming event yielded by GeminiClient."""

    type: LLMStreamEventType
    text: str | None = None
    provider: str = "google"
    model: str
    finish_reason: str | None = None
    usage: LLMUsage | None = None
