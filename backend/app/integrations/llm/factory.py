from __future__ import annotations

from app.core.config import Settings
from app.integrations.llm.providers.bedrock_provider import BedrockProvider
from app.integrations.llm.registry import ProviderRegistry


def build_provider_registry(settings: Settings) -> ProviderRegistry:
    """Instantiate and register the AWS Bedrock provider adapter."""
    registry = ProviderRegistry()
    registry.register(
        BedrockProvider(
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            aws_session_token=settings.aws_session_token,
            aws_profile=settings.aws_profile,
        )
    )
    return registry
