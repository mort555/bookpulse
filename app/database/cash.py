from __future__ import annotations

from typing import cast

from fastapi import Request
from redis.asyncio import Redis

from app.core.config import get_settings


def create_redis_client() -> Redis:  # type:ignore
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        max_connections=settings.redis_max_connections,
    )


async def get_redis(request: Request) -> Redis:  # type: ignore
    return cast(Redis, request.app.state.redis)  # type: ignore


async def close_redis(redis_client: Redis) -> None:  # type: ignore
    await redis_client.aclose()  # type: ignore[attr-defined]
