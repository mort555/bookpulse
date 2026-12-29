from collections.abc import Awaitable, Callable
from functools import wraps
from math import ceil
from time import monotonic
from typing import Any

from app.core.exceptions import TooManyRequestsError
from app.schemas.user import UserLoginSchema
from cachetools import TTLCache
from fastapi import Request


def rate_limit_decorator(
    login_attempts_cache: TTLCache[tuple[str, str], list[float]],
    max_attempts: int,
    window_seconds: int,
    error_message: str,
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    def decorator(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            request: Request = kwargs["request"]
            body: UserLoginSchema = kwargs["body"]

            ip = request.client.host if request.client else "unknown"
            email = body.email.strip().lower()
            key = (email, ip)
            now = monotonic()
            attempts = login_attempts_cache.get(key, [])
            attempts = [
                attempt for attempt in attempts if now - attempt < window_seconds
            ]

            if len(attempts) >= max_attempts:
                retry_after = max(
                    1,
                    ceil(attempts[0] + window_seconds - now),
                )
                raise TooManyRequestsError(
                    detail=error_message,
                    headers={"Retry-After": str(retry_after)},
                )

            attempts.append(now)
            login_attempts_cache[key] = attempts
            return await func(*args, **kwargs)

        return wrapper

    return decorator
