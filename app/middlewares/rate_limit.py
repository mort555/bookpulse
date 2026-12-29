from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import ceil
from time import monotonic

from cachetools import TTLCache
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.exceptions import TooManyRequestsError

REQUEST_LIMIT = 120
WINDOW_SECONDS = 60


@dataclass
class RequestCounter:
    requests: list[float]


# Локальний кеш; лічильник зникає через 60 секунд після останнього дозволеного запиту.
ip_counters: TTLCache[str, RequestCounter] = TTLCache(
    maxsize=10_000,
    ttl=WINDOW_SECONDS,
)


class SlidingWindowRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Якщо IP недоступна, використовуємо спільне значення "unknown".
        client_ip = request.client.host if request.client else "unknown"
        now = monotonic()

        counter = ip_counters.get(client_ip)

        if counter is None:
            counter = RequestCounter(requests=[])

        # Залишаємо лише запити, що потрапляють у поточні 60 секунд.
        counter.requests = [
            timestamp
            for timestamp in counter.requests
            if now - timestamp < WINDOW_SECONDS
        ]

        if len(counter.requests) >= REQUEST_LIMIT:
            # Retry-After вимагає цілу кількість секунд, округлюємо вгору.
            seconds_to_wait = max(
                1,
                ceil(counter.requests[0] + WINDOW_SECONDS - now),
            )
            error = TooManyRequestsError(headers={"Retry-After": str(seconds_to_wait)})
            # Middleware повертає відповідь напряму, бо її винятки не обробляє FastAPI.
            return JSONResponse(
                status_code=error.status_code,
                content={"error": error.label, "detail": error.detail},
                headers=error.headers,
            )

        counter.requests.append(now)
        # TTL має бути від останнього дозволеного запиту, щоб зберегти рухоме вікно.
        ip_counters[client_ip] = counter
        return await call_next(request)
