from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import ceil
from time import monotonic

from cachetools import TTLCache
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.exceptions import TooManyRequestsError

REQUEST_LIMIT = 120
WINDOW_SECONDS = 60


@dataclass
class RequestCounter:
    count: int
    expires_at: float


# Кеш локальний для цього процесу. Запис автоматично зникає через 60 секунд.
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
            # Вікно починається з першого запиту цієї IP.
            counter = RequestCounter(
                count=0,
                expires_at=now + WINDOW_SECONDS,
            )
            ip_counters[client_ip] = counter

        # Змінюємо об'єкт на місці, щоб не перезапускати його TTL на кожному запиті.
        counter.count += 1

        # - Після перевищення повертати `429` і заголовок `Retry-After`, який повідомляє, скільки чекати.
        if counter.count > REQUEST_LIMIT:
            # Retry-After вимагає цілу кількість секунд, округлюємо вгору.
            seconds_to_wait = max(1, ceil(counter.expires_at - now))
            raise TooManyRequestsError(headers={"Retry-After": str(seconds_to_wait)})

        return await call_next(request)


# дописати ще один middleware, Не більше 5 входів за 15 хвилин на пару email + IP
