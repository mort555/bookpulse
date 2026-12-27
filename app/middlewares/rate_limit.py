from collections.abc import Awaitable, Callable
from hashlib import sha256

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.exceptions import TooManyRequestsError
from app.database.cache import redis_manager
from app.repository.rate_limit import RateLimitRepository


class SlidingWindowRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        client_ip = request.client.host if request.client else "unknown"
        settings = get_settings()
        ip_hash = sha256(client_ip.encode("utf-8")).hexdigest()
        async with redis_manager.session() as cache:
            retry_after = await RateLimitRepository(cache).consume(
                f"rate_limit:sliding:ip:{ip_hash}",
                limit=settings.request_limit,
                window_seconds=settings.request_window_seconds,
            )
        if retry_after is not None:
            error = TooManyRequestsError(headers={"Retry-After": str(retry_after)})
            return JSONResponse(
                status_code=error.status_code,
                content={"error": error.label, "detail": error.detail},
                headers=error.headers,
            )

        return await call_next(request)
