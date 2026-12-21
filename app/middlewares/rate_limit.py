from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.database.cache import redis_manager
from app.database.session import database_manager
from app.services.audit import write_audit_log
from app.services.rate_limit import consume_rate_limit, rate_limit_response

_GLOBAL_LIMIT = 120
_GLOBAL_WINDOW_MS = 60_000


class SlidingWindowRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"
        key = f"rate_limit:global:{client_ip}"

        async with redis_manager.session() as redis:
            retry_after = await consume_rate_limit(
                redis,
                key=key,
                limit=_GLOBAL_LIMIT,
                window_ms=_GLOBAL_WINDOW_MS,
            )

        if retry_after is not None:
            async with database_manager.session() as db:
                await write_audit_log(
                    db,
                    action="rate_limit_exceeded",
                    entity="request",
                    entity_id=None,
                    user_id=None,
                    details={
                        "path": path,
                        "client_ip": client_ip,
                        "limit": _GLOBAL_LIMIT,
                        "window_seconds": _GLOBAL_WINDOW_MS // 1000,
                        "retry_after": retry_after,
                    },
                )
            return rate_limit_response(
                client_ip=client_ip,
                path=path,
                limit=_GLOBAL_LIMIT,
                window_ms=_GLOBAL_WINDOW_MS,
                retry_after=retry_after,
            )

        return await call_next(request)
