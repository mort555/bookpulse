import secrets
from math import ceil
from time import time
from typing import cast

from app.database.cache import RedisClient


class RateLimitRepository:
    def __init__(self, cache: RedisClient) -> None:
        self.cache = cache

    async def consume(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> int | None:
        now = time()
        member = secrets.token_urlsafe(12)

        async with self.cache.pipeline(transaction=True) as pipeline:
            pipeline.zremrangebyscore(key, "-inf", now - window_seconds)
            pipeline.zadd(key, {member: now})
            pipeline.zcard(key)
            pipeline.expire(key, window_seconds)
            results = await pipeline.execute()  # type: ignore
            _, _, count, _ = cast(list[int], results)

        if count <= limit:
            return None

        await self.cache.zrem(key, member)
        oldest = await self.cache.zrange(key, 0, 0, withscores=True)
        if not oldest:
            return 1

        return max(1, ceil(float(oldest[0][1]) + window_seconds - now))
