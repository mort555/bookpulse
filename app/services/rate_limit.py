import secrets
import time
from typing import Protocol, cast

from app.core.logging import logger
from app.database.cache import RedisClient
from fastapi.responses import JSONResponse

_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call("ZREMRANGEBYSCORE", key, "-inf", now - window)
local count = redis.call("ZCARD", key)

if count >= limit then
    local oldest = redis.call("ZRANGE", key, 0, 0, "WITHSCORES")
    local retry_after = math.ceil((tonumber(oldest[2]) + window - now) / 1000)
    redis.call("PEXPIRE", key, window)
    return {0, retry_after}
end

redis.call("ZADD", key, now, member)
redis.call("PEXPIRE", key, window)
return {1, 0}
"""


class _RedisEvalClient(Protocol):
    async def eval(
        self, script: str, numkeys: int, *keys_and_args: str | int
    ) -> list[int]: ...


async def consume_rate_limit(
    redis: RedisClient,
    *,
    key: str,
    limit: int,
    window_ms: int,
) -> int | None:
    now_ms = int(time.time() * 1000)
    member = f"{now_ms}:{secrets.token_urlsafe(16)}"
    eval_client = cast(_RedisEvalClient, redis)
    result = await eval_client.eval(
        _SLIDING_WINDOW_SCRIPT,
        1,
        key,
        now_ms,
        window_ms,
        limit,
        member,
    )
    if int(result[0]) == 1:
        return None
    return max(1, int(result[1]))


def rate_limit_response(
    *,
    client_ip: str,
    path: str,
    limit: int,
    window_ms: int,
    retry_after: int,
) -> JSONResponse:
    logger.warning(
        "rate_limit_exceeded",
        client_ip=client_ip,
        path=path,
        limit=limit,
        window_seconds=window_ms // 1000,
        retry_after=retry_after,
    )
    return JSONResponse(
        status_code=429,
        content={
            "error": "RATE_LIMIT_EXCEEDED",
            "detail": "Too many requests",
        },
        headers={"Retry-After": str(retry_after)},
    )
