from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config as BotocoreConfig
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
    PartialCredentialsError,
    ReadTimeoutError,
)

from app.integrations.llm.base import (
    BaseLLMProvider,
    LLMNonRetryableError,
    LLMProviderError,
    LLMRetryableError,
)
from app.schemas.llm import (
    LLMCapabilities,
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMStreamEventType,
    LLMUsage,
)

logger = logging.getLogger(__name__)

_RETRYABLE_ERROR_CODES = {
    "ThrottlingException",
    "TooManyRequestsException",
    "ServiceUnavailableException",
    "ModelTimeoutException",
    "ModelNotReadyException",
    "InternalServerException",
}

_AUTH_ERROR_CODES = {
    "AccessDeniedException",
    "UnrecognizedClientException",
    "InvalidSignatureException",
    "ExpiredTokenException",
    "InvalidClientTokenId",
}


@dataclass(frozen=True)
class DiscoveredBedrockModel:
    """Metadata for a Bedrock model or inference profile discovered from AWS."""

    id: str
    vendor: str
    model_name: str
    display_name: str
    supports_streaming: bool


def _infer_vendor(model_id: str, fallback: str = "bedrock") -> str:
    lowered = model_id.lower()
    # Handle cross-region inference profile prefixes like us.qwen.*, global.anthropic.*
    parts = lowered.split(".")
    for part in parts[:2]:
        if part in {"qwen", "anthropic", "amazon", "meta", "mistral", "cohere", "deepseek", "ai21", "openai"}:
            return part
    return fallback.lower() or "bedrock"


def _vendor_label(vendor: str) -> str:
    labels = {
        "qwen": "Qwen",
        "anthropic": "Anthropic",
        "amazon": "Amazon",
        "meta": "Meta",
        "mistral": "Mistral",
        "cohere": "Cohere",
        "deepseek": "DeepSeek",
        "ai21": "AI21",
        "openai": "OpenAI",
    }
    return labels.get(vendor.lower(), vendor.capitalize())


class BedrockProvider(BaseLLMProvider):
    """AWS Bedrock adapter using boto3 Converse / ConverseStream and model discovery."""

    provider_name = "bedrock"

    def __init__(
        self,
        *,
        region_name: str = "us-east-1",
        aws_access_key_id: str = "",
        aws_secret_access_key: str = "",
        aws_session_token: str = "",
        aws_profile: str = "",
        runtime_client: Any | None = None,
        control_client: Any | None = None,
    ) -> None:
        self._region_name = region_name.strip() or "us-east-1"
        self._aws_access_key_id = aws_access_key_id.strip()
        self._aws_secret_access_key = aws_secret_access_key.strip()
        self._aws_session_token = aws_session_token.strip()
        self._aws_profile = aws_profile.strip()
        self._runtime_client = runtime_client
        self._control_client = control_client

    def _create_session(self) -> boto3.Session:
        kwargs: dict[str, Any] = {"region_name": self._region_name}
        if self._aws_profile:
            kwargs["profile_name"] = self._aws_profile
        if self._aws_access_key_id and self._aws_secret_access_key:
            kwargs["aws_access_key_id"] = self._aws_access_key_id
            kwargs["aws_secret_access_key"] = self._aws_secret_access_key
            if self._aws_session_token:
                kwargs["aws_session_token"] = self._aws_session_token
        return boto3.Session(**kwargs)

    def validate_configuration(self) -> bool:
        if self._runtime_client is not None:
            return True
        if bool(self._aws_access_key_id) != bool(self._aws_secret_access_key):
            return False
        if self._aws_access_key_id and self._aws_secret_access_key:
            return True
        try:
            session = self._create_session()
            creds = session.get_credentials()
            return creds is not None and bool(creds.access_key)
        except Exception:
            return False

    def get_capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(
            provider=self.provider_name,
            supports_streaming=True,
            supports_system_prompt=True,
            supports_usage_in_stream=True,
        )

    def _get_runtime_client(self, timeout_seconds: float) -> Any:
        if self._runtime_client is not None:
            return self._runtime_client
        if not self.validate_configuration():
            raise LLMNonRetryableError(
                "AWS Bedrock credentials are not configured.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        session = self._create_session()
        cfg = BotocoreConfig(
            connect_timeout=min(10.0, timeout_seconds),
            read_timeout=timeout_seconds,
            retries={"max_attempts": 2, "mode": "standard"},
        )
        return session.client("bedrock-runtime", config=cfg)

    def _get_control_client(self, timeout_seconds: float = 15.0) -> Any:
        if self._control_client is not None:
            return self._control_client
        if not self.validate_configuration():
            raise LLMNonRetryableError(
                "AWS Bedrock credentials are not configured.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        session = self._create_session()
        cfg = BotocoreConfig(
            connect_timeout=5.0,
            read_timeout=timeout_seconds,
            retries={"max_attempts": 2, "mode": "standard"},
        )
        return session.client("bedrock", config=cfg)

    @staticmethod
    def _build_converse_kwargs(request: LLMRequest) -> dict[str, Any]:
        # Bedrock Converse requires strictly alternating user/assistant roles starting with user.
        converse_messages: list[dict[str, Any]] = []
        for msg in request.messages:
            if msg.role == "system" or not msg.content:
                continue
            if converse_messages and converse_messages[-1]["role"] == msg.role:
                converse_messages[-1]["content"].append({"text": msg.content})
            else:
                converse_messages.append(
                    {
                        "role": msg.role,
                        "content": [{"text": msg.content}],
                    }
                )

        if converse_messages and converse_messages[0]["role"] != "user":
            converse_messages = converse_messages[1:]

        inference_config: dict[str, Any] = {
            "maxTokens": request.max_output_tokens or 2048,
        }
        if request.temperature is not None:
            inference_config["temperature"] = request.temperature

        kwargs: dict[str, Any] = {
            "modelId": request.model,
            "messages": converse_messages,
            "inferenceConfig": inference_config,
        }
        if request.system_instructions:
            kwargs["system"] = [{"text": request.system_instructions}]
        return kwargs

    @staticmethod
    def _extract_usage(usage_obj: dict[str, Any] | None) -> LLMUsage | None:
        if not usage_obj:
            return None
        input_tokens = usage_obj.get("inputTokens")
        output_tokens = usage_obj.get("outputTokens")
        total_tokens = usage_obj.get("totalTokens")
        if total_tokens is None and input_tokens is not None and output_tokens is not None:
            total_tokens = input_tokens + output_tokens
        return LLMUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )

    def _translate_error(self, exc: Exception) -> LLMProviderError:
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, (NoCredentialsError, PartialCredentialsError)):
            return LLMNonRetryableError(
                "AWS Bedrock credentials are missing or incomplete.",
                provider=self.provider_name,
                code="missing_credentials",
            )
        if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError, TimeoutError)):
            return LLMRetryableError(
                "AWS Bedrock request timed out.",
                provider=self.provider_name,
                code="timeout",
            )
        if isinstance(exc, EndpointConnectionError):
            return LLMRetryableError(
                f"Unable to connect to AWS Bedrock in region {self._region_name}.",
                provider=self.provider_name,
                code="connection_error",
            )
        if isinstance(exc, ClientError):
            err = exc.response.get("Error", {})
            err_code = str(err.get("Code", ""))
            err_msg = str(err.get("Message", "AWS Bedrock request failed."))
            status_code = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 500)

            if err_code in _AUTH_ERROR_CODES or status_code in {401, 403}:
                return LLMNonRetryableError(
                    f"AWS Bedrock access denied ({err_code or status_code}): {err_msg}",
                    provider=self.provider_name,
                    code="authentication_error",
                )
            if err_code == "ValidationException" or status_code in {400, 404}:
                return LLMNonRetryableError(
                    f"AWS Bedrock rejected the request ({err_code or status_code}): {err_msg}",
                    provider=self.provider_name,
                    code="invalid_request",
                )
            if err_code in _RETRYABLE_ERROR_CODES or status_code in {429, 500, 502, 503, 504}:
                code_name = "rate_limit" if "Throttling" in err_code or status_code == 429 else "server_error"
                return LLMRetryableError(
                    f"AWS Bedrock temporary error ({err_code or status_code}): {err_msg}",
                    provider=self.provider_name,
                    code=code_name,
                )
            return LLMNonRetryableError(
                f"AWS Bedrock error ({err_code or status_code}): {err_msg}",
                provider=self.provider_name,
                code="provider_error",
            )
        if isinstance(exc, BotoCoreError):
            return LLMRetryableError(
                f"AWS Bedrock client error: {exc}",
                provider=self.provider_name,
                code="connection_error",
            )
        return LLMRetryableError(
            "Unexpected AWS Bedrock communication failure.",
            provider=self.provider_name,
            code="provider_error",
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        client = self._get_runtime_client(request.timeout_seconds)
        kwargs = self._build_converse_kwargs(request)
        try:
            response = await asyncio.to_thread(client.converse, **kwargs)
        except Exception as exc:
            raise self._translate_error(exc) from exc

        blocks = response.get("output", {}).get("message", {}).get("content", [])
        text_parts = [block["text"] for block in blocks if isinstance(block, dict) and "text" in block]
        return LLMResponse(
            content="".join(text_parts),
            provider=_infer_vendor(request.model, self.provider_name),
            model=request.model,
            finish_reason=response.get("stopReason"),
            usage=self._extract_usage(response.get("usage")),
            request_id=response.get("ResponseMetadata", {}).get("RequestId"),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamEvent]:
        client = self._get_runtime_client(request.timeout_seconds)
        kwargs = self._build_converse_kwargs(request)
        vendor = _infer_vendor(request.model, self.provider_name)

        try:
            response = await asyncio.to_thread(client.converse_stream, **kwargs)
        except Exception as exc:
            raise self._translate_error(exc) from exc

        event_stream = response.get("stream")
        request_id = response.get("ResponseMetadata", {}).get("RequestId")

        yield LLMStreamEvent(
            type=LLMStreamEventType.STARTED,
            provider=vendor,
            model=request.model,
            request_id=request_id,
        )

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[LLMStreamEvent | BaseException | None] = asyncio.Queue()
        cancel_event = threading.Event()

        def _pump_stream() -> None:
            finish_reason: str | None = None
            usage: LLMUsage | None = None
            try:
                for raw_event in event_stream:
                    if cancel_event.is_set():
                        return
                    if "contentBlockDelta" in raw_event:
                        delta = raw_event["contentBlockDelta"].get("delta", {})
                        text = delta.get("text")
                        if text:
                            loop.call_soon_threadsafe(
                                queue.put_nowait,
                                LLMStreamEvent(
                                    type=LLMStreamEventType.DELTA,
                                    text=text,
                                    provider=vendor,
                                    model=request.model,
                                ),
                            )
                    elif "messageStop" in raw_event:
                        finish_reason = raw_event["messageStop"].get("stopReason")
                    elif "metadata" in raw_event:
                        usage = self._extract_usage(raw_event["metadata"].get("usage"))
                        if usage is not None:
                            loop.call_soon_threadsafe(
                                queue.put_nowait,
                                LLMStreamEvent(
                                    type=LLMStreamEventType.USAGE,
                                    provider=vendor,
                                    model=request.model,
                                    usage=usage,
                                ),
                            )

                if not cancel_event.is_set():
                    loop.call_soon_threadsafe(
                        queue.put_nowait,
                        LLMStreamEvent(
                            type=LLMStreamEventType.COMPLETED,
                            provider=vendor,
                            model=request.model,
                            finish_reason=finish_reason or "end_turn",
                            usage=usage,
                            request_id=request_id,
                        ),
                    )
            except Exception as exc:
                if not cancel_event.is_set():
                    loop.call_soon_threadsafe(queue.put_nowait, self._translate_error(exc))
            finally:
                if hasattr(event_stream, "close"):
                    try:
                        event_stream.close()
                    except Exception:
                        pass
                loop.call_soon_threadsafe(queue.put_nowait, None)

        worker = threading.Thread(target=_pump_stream, daemon=True)
        worker.start()

        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            cancel_event.set()

    def _discover_models_sync(self) -> list[DiscoveredBedrockModel]:
        client = self._get_control_client()
        discovered: dict[str, DiscoveredBedrockModel] = {}

        fm_resp = client.list_foundation_models(byOutputModality="TEXT")
        for summary in fm_resp.get("modelSummaries", []):
            lifecycle = (summary.get("modelLifecycle") or {}).get("status", "ACTIVE")
            if lifecycle != "ACTIVE":
                continue
            inference_types = summary.get("inferenceTypesSupported") or []
            if "ON_DEMAND" not in inference_types:
                continue

            model_id = str(summary.get("modelId", "")).strip()
            if not model_id:
                continue
            raw_provider = str(summary.get("providerName") or "")
            vendor = _infer_vendor(model_id, raw_provider)
            model_name = str(summary.get("modelName") or model_id)
            supports_streaming = bool(summary.get("responseStreamingSupported", True))
            discovered[model_id] = DiscoveredBedrockModel(
                id=model_id,
                vendor=vendor,
                model_name=model_id,
                display_name=f"{_vendor_label(vendor)} · {model_name}",
                supports_streaming=supports_streaming,
            )

        # Also discover active cross-region / system inference profiles (needed for newer models)
        try:
            paginator_args: dict[str, Any] = {}
            while True:
                prof_resp = client.list_inference_profiles(**paginator_args)
                for prof in prof_resp.get("inferenceProfileSummaries", []):
                    if prof.get("status") != "ACTIVE":
                        continue
                    prof_id = str(prof.get("inferenceProfileId", "")).strip()
                    if not prof_id:
                        continue
                    vendor = _infer_vendor(prof_id)
                    prof_name = str(prof.get("inferenceProfileName") or prof_id)
                    if prof_id not in discovered:
                        discovered[prof_id] = DiscoveredBedrockModel(
                            id=prof_id,
                            vendor=vendor,
                            model_name=prof_id,
                            display_name=f"{_vendor_label(vendor)} · {prof_name}",
                            supports_streaming=True,
                        )
                next_token = prof_resp.get("nextToken")
                if not next_token:
                    break
                paginator_args["nextToken"] = next_token
        except ClientError as exc:
            logger.info(
                "Skipping Bedrock inference profile discovery: %s",
                exc.response.get("Error", {}).get("Code", "ClientError"),
            )

        return sorted(
            discovered.values(),
            key=lambda m: (0 if "qwen" in m.id.lower() or m.vendor == "qwen" else 1, m.display_name.lower()),
        )

    async def list_available_models(self) -> list[DiscoveredBedrockModel]:
        """Query AWS Bedrock for active TEXT models and inference profiles."""
        try:
            return await asyncio.to_thread(self._discover_models_sync)
        except Exception as exc:
            raise self._translate_error(exc) from exc
