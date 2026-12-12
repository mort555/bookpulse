from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING

from redis.asyncio import Redis

from app.core.config import get_settings

if TYPE_CHECKING:
    type RedisClient = Redis[bytes]
else:
    RedisClient = Redis


class RedisSessionManager:
    def __init__(self, host: str, port: int, db: int, password: str | None = None):
        self._host = host
        self._port = port
        self._db = db
        self._password = password
        self._redis_client: RedisClient | None = None

    def _create_client(self) -> RedisClient:
        return Redis(
            host=self._host,
            port=self._port,
            db=self._db,
            password=self._password,
        )

    async def is_connected(self) -> bool:
        if self._redis_client is None:
            self._redis_client = self._create_client()
        await self._redis_client.ping()
        return True

    async def close(self) -> None:
        redis_client = self._redis_client
        if redis_client is None:
            return
        await redis_client.aclose()  # type: ignore[attr-defined]
        self._redis_client = None

    @contextlib.asynccontextmanager
    async def session(self) -> AsyncGenerator[RedisClient, None]:
        redis_client = self._redis_client
        if redis_client is None:
            raise RuntimeError("Redis is not initialized")
        yield redis_client


# Створюємо глобальний об'єкт менеджера Redis
redis_manager = RedisSessionManager(
    host=get_settings().redis_host,
    port=get_settings().redis_port,
    db=get_settings().redis_db,
    password=get_settings().redis_password,
)


async def get_redis() -> AsyncGenerator[RedisClient, None]:
    async with redis_manager.session() as redis:
        yield redis
