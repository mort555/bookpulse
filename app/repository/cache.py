from app.database.cache import RedisClient


class CacheRepository:
    def __init__(self, cache: RedisClient) -> None:
        self.cache = cache

    async def delete_if_exists(self, key: str) -> bool:
        return bool(await self.cache.delete(key))

    async def exists(self, key: str) -> bool:
        return bool(await self.cache.exists(key))
    
    async def delete_keys_by_pattern(self, pattern: str) -> int:
        count = 0
        async for key in self.cache.scan_iter(match=pattern):
            await self.cache.delete(key)
            count += 1
        return count
    
    async def create(
        self,
        key: str,
        value: str | bytes,
        *,
        ttl_seconds: int | None = None,
    ) -> bool:
        return bool(await self.cache.set(key, value, ex=ttl_seconds, nx=True))
