from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.exceptions import BadRequestError, ServiceUnavailableError
from app.integrations.llm.base import LLMProviderError
from app.integrations.llm.registry import ProviderRegistry
from app.schemas.llm import LLMRequest, LLMResponse, LLMStreamEvent, LLMStreamEventType
from app.services.failover_service import FailoverService
from app.services.model_registry import RegisteredModel

logger = logging.getLogger(__name__)


@dataclass
class OrchestratedGenerateResult:
    """Result returned by non-streaming LLM orchestration."""

    response: LLMResponse
    requested_model_id: str
    actual_model_id: str
    failover_used: bool
    failover_reason: str | None


@dataclass
class OrchestratedStreamChunk:
    """Normalized stream event enriched with orchestrator attribution metadata."""

    event: LLMStreamEvent
    requested_model_id: str
    actual_model_id: str
    failover_used: bool
    failover_reason: str | None


class LLMOrchestrator:
    """Executes provider-agnostic LLM calls with safe pre-stream failover."""

    def __init__(
        self,
        provider_registry: ProviderRegistry,
        failover_service: FailoverService,
    ) -> None:
        self._provider_registry = provider_registry
        self._failover_service = failover_service

    def _map_provider_error(self, error: LLMProviderError) -> Exception:
        if not error.retryable and error.code in {"invalid_request"}:
            return BadRequestError(error.message, code=error.code)
        return ServiceUnavailableError(error.message, code=error.code)

    async def generate(
        self,
        primary_model: RegisteredModel,
        request: LLMRequest,
    ) -> OrchestratedGenerateResult:
        """Execute non-streaming generation with configured failover on retryable errors."""
        candidates = self._failover_service.get_candidate_chain(primary_model)
        last_error: LLMProviderError | None = None
        first_failure_message: str | None = None

        for idx, candidate in enumerate(candidates):
            provider = self._provider_registry.get(candidate.provider)
            if provider is None:
                continue

            candidate_request = request.model_copy(update={"model": candidate.model_name})
            try:
                response = await provider.generate(candidate_request)
                failover_used = idx > 0
                failover_reason = (
                    f"{primary_model.display_name} was unavailable ({first_failure_message}). "
                    f"Generated using fallback {candidate.display_name}."
                    if failover_used
                    else None
                )
                return OrchestratedGenerateResult(
                    response=response,
                    requested_model_id=primary_model.id,
                    actual_model_id=candidate.id,
                    failover_used=failover_used,
                    failover_reason=failover_reason,
                )
            except LLMProviderError as exc:
                last_error = exc
                if first_failure_message is None:
                    first_failure_message = exc.code.replace("_", " ")
                has_next = idx + 1 < len(candidates)
                if has_next and self._failover_service.can_failover(exc):
                    logger.warning(
                        "LLM generate failover triggered",
                        extra={
                            "extra_fields": {
                                "failed_provider": candidate.provider,
                                "reason_code": exc.code,
                                "next_provider": candidates[idx + 1].provider,
                            }
                        },
                    )
                    continue
                raise self._map_provider_error(exc) from exc

        assert last_error is not None
        raise self._map_provider_error(last_error)

    async def stream(
        self,
        primary_model: RegisteredModel,
        request: LLMRequest,
    ) -> AsyncIterator[OrchestratedStreamChunk]:
        """Stream LLM events with safe pre-stream failover and mid-stream error transparency."""
        candidates = self._failover_service.get_candidate_chain(primary_model)
        first_failure_message: str | None = None

        for idx, candidate in enumerate(candidates):
            provider = self._provider_registry.get(candidate.provider)
            if provider is None:
                continue

            candidate_request = request.model_copy(update={"model": candidate.model_name})
            failover_used = idx > 0
            failover_reason = (
                f"{primary_model.display_name} was unavailable ({first_failure_message}). "
                f"Switched to configured fallback {candidate.display_name}."
                if failover_used
                else None
            )

            emitted_text = False
            started_sent = False

            try:
                async for event in provider.stream(candidate_request):
                    if event.type == LLMStreamEventType.STARTED:
                        started_sent = True
                        yield OrchestratedStreamChunk(
                            event=event,
                            requested_model_id=primary_model.id,
                            actual_model_id=candidate.id,
                            failover_used=failover_used,
                            failover_reason=failover_reason,
                        )
                        continue

                    if event.type == LLMStreamEventType.DELTA and event.text:
                        emitted_text = True

                    yield OrchestratedStreamChunk(
                        event=event,
                        requested_model_id=primary_model.id,
                        actual_model_id=candidate.id,
                        failover_used=failover_used,
                        failover_reason=failover_reason,
                    )
                return
            except asyncio.CancelledError:
                raise
            except LLMProviderError as exc:
                if first_failure_message is None:
                    first_failure_message = exc.code.replace("_", " ")

                has_next = idx + 1 < len(candidates)
                if not emitted_text and has_next and self._failover_service.can_failover(exc):
                    logger.warning(
                        "LLM stream pre-content failover triggered",
                        extra={
                            "extra_fields": {
                                "failed_provider": candidate.provider,
                                "reason_code": exc.code,
                                "started_sent": started_sent,
                                "next_provider": candidates[idx + 1].provider,
                            }
                        },
                    )
                    continue

                yield OrchestratedStreamChunk(
                    event=LLMStreamEvent(
                        type=LLMStreamEventType.ERROR,
                        provider=candidate.provider,
                        model=candidate.model_name,
                        error_code=exc.code,
                        error_message=exc.message,
                        retryable=exc.retryable,
                    ),
                    requested_model_id=primary_model.id,
                    actual_model_id=candidate.id,
                    failover_used=failover_used,
                    failover_reason=failover_reason,
                )
                return
