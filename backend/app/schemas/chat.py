from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    """Request payload for POST /api/v1/chat and POST /api/v1/chat/stream."""

    conversation_id: str | None = None
    message: str = Field(..., min_length=1, max_length=32000)
    model: str | None = None


class ChatResponse(BaseModel):
    """Structured response payload for POST /api/v1/chat."""

    conversation_id: str
    message_id: str
    role: Literal["assistant"] = "assistant"
    content: str
    status: Literal["completed"] = "completed"
    provider: str
    model: str
    finish_reason: str | None = None
    usage_metadata: dict[str, int] | None = None
    failover_used: bool = False
    failover_reason: str | None = None


class MessageRead(BaseModel):
    """Serialized persisted message."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    role: str
    content: str
    provider: str | None = None
    model: str | None = None
    usage_metadata: dict[str, int] | None = None
    finish_reason: str | None = None
    created_at: datetime


class ConversationSummary(BaseModel):
    """Conversation metadata item in sidebar history."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Response payload for GET /api/v1/conversations."""

    conversations: list[ConversationSummary]


class ConversationDetailResponse(BaseModel):
    """Response payload for GET /api/v1/conversations/{conversation_id}."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageRead]


class DependencyHealth(BaseModel):
    """Health status for an infrastructure dependency."""

    status: Literal["ok", "unavailable"]


class ProviderConfigHealth(BaseModel):
    """Non-secret configuration status for an LLM provider."""

    configured: bool


class LLMHealthSummary(BaseModel):
    """Non-secret LLM configuration summary returned by /health."""

    default_provider: str
    default_model: str
    failover_enabled: bool
    providers: dict[str, ProviderConfigHealth]


class HealthResponse(BaseModel):
    """Response payload for GET /api/v1/health."""

    status: Literal["ok", "degraded"]
    database: DependencyHealth
    redis: DependencyHealth
    llm: LLMHealthSummary
