from __future__ import annotations

import logging
from typing import Any

from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class RedisService:
    """Reusable async Redis service for health checks and future caching/rate-limiting."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._client: Redis | None = None

    async def connect(self) -> None:
        """Initialize the Redis client connection pool."""
        if self._client is None:
            self._client = Redis.from_url(
                self._redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )

    async def close(self) -> None:
        """Close the Redis client cleanly."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def ping(self) -> bool:
        """Check Redis connectivity without raising on transient outages."""
        try:
            if self._client is None:
                await self.connect()
            assert self._client is not None
            return bool(await self._client.ping())
        except Exception as exc:
            logger.warning("Redis health check failed: %s", type(exc).__name__)
            return False

    async def get_value(self, key: str) -> str | None:
        """Read a string value from Redis (foundation for future caching)."""
        if self._client is None:
            await self.connect()
        assert self._client is not None
        return await self._client.get(key)

    async def set_value(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        """Write a string value to Redis with optional TTL."""
        if self._client is None:
            await self.connect()
        assert self._client is not None
        await self._client.set(key, str(value), ex=ttl_seconds)
