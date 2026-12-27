import secrets
from hashlib import sha256

from app.database.cache import RedisClient
from redis.exceptions import WatchError

_PASSWORD_RESET_TOKEN_TTL_SECONDS = 30 * 60


class TokenRepository:
    def __init__(self, cache: RedisClient) -> None:
        self.cache = cache

    async def store_refresh_jti(
        self, user_id: int, jti: str, *, ttl_seconds: int
    ) -> None:
        current_key = f"refresh_current:{user_id}"

        async with self.cache.pipeline(transaction=True) as pipeline:
            while True:
                try:
                    await pipeline.watch(current_key)
                    previous_jti = await pipeline.get(current_key)
                    if isinstance(previous_jti, bytes):
                        previous_jti = previous_jti.decode("utf-8")

                    pipeline.multi()
                    if previous_jti is not None and previous_jti != jti:
                        pipeline.delete(f"refresh:{user_id}:{previous_jti}")
                    pipeline.set(f"refresh:{user_id}:{jti}", "1", ex=ttl_seconds)
                    pipeline.set(current_key, jti, ex=ttl_seconds)
                    await pipeline.execute()
                    return
                except WatchError:
                    continue

    async def consume_refresh_jti(self, user_id: int, jti: str) -> bool:
        current_key = f"refresh_current:{user_id}"
        token_key = f"refresh:{user_id}:{jti}"

        async with self.cache.pipeline(transaction=True) as pipeline:
            try:
                await pipeline.watch(current_key, token_key)
                current_jti = await pipeline.get(current_key)
                if isinstance(current_jti, bytes):
                    current_jti = current_jti.decode("utf-8")
                if current_jti != jti or await pipeline.get(token_key) is None:
                    await pipeline.unwatch()
                    return False

                pipeline.multi()
                pipeline.delete(token_key)
                pipeline.delete(current_key)
                deleted, _ = await pipeline.execute()
                return bool(deleted)
            except WatchError:
                return False

    async def rotate_refresh_jti(
        self,
        user_id: int,
        old_jti: str,
        new_jti: str,
        *,
        ttl_seconds: int,
    ) -> bool:
        current_key = f"refresh_current:{user_id}"
        old_token_key = f"refresh:{user_id}:{old_jti}"
        new_token_key = f"refresh:{user_id}:{new_jti}"

        async with self.cache.pipeline(transaction=True) as pipeline:
            while True:
                try:
                    await pipeline.watch(current_key, old_token_key)
                    current_jti = await pipeline.get(current_key)
                    if isinstance(current_jti, bytes):
                        current_jti = current_jti.decode("utf-8")
                    if (
                        current_jti != old_jti
                        or await pipeline.get(old_token_key) is None
                    ):
                        await pipeline.unwatch()
                        return False

                    pipeline.multi()
                    pipeline.delete(old_token_key)
                    pipeline.set(new_token_key, "1", ex=ttl_seconds)
                    pipeline.set(current_key, new_jti, ex=ttl_seconds)
                    await pipeline.execute()
                    return True
                except WatchError:
                    continue

    async def revoke_current_refresh_jti(self, user_id: int) -> None:
        current_key = f"refresh_current:{user_id}"

        async with self.cache.pipeline(transaction=True) as pipeline:
            while True:
                try:
                    await pipeline.watch(current_key)
                    current_jti = await pipeline.get(current_key)
                    if current_jti is None:
                        await pipeline.unwatch()
                        return
                    if isinstance(current_jti, bytes):
                        current_jti = current_jti.decode("utf-8")

                    pipeline.multi()
                    pipeline.delete(f"refresh:{user_id}:{current_jti}")
                    pipeline.delete(current_key)
                    await pipeline.execute()
                    return
                except WatchError:
                    continue

    async def create_password_reset_token(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        digest = sha256(token.encode("utf-8")).hexdigest()
        await self.cache.set(
            f"pwreset:{digest}",
            str(user_id),
            ex=_PASSWORD_RESET_TOKEN_TTL_SECONDS,
        )
        return token

    async def consume_password_reset_token(self, token: str) -> int | None:
        digest = sha256(token.encode("utf-8")).hexdigest()
        user_id = await self.cache.getdel(f"pwreset:{digest}")
        if user_id is None:
            return None
        return int(user_id.decode("utf-8"))

    async def delete_password_reset_token(self, token: str) -> None:
        digest = sha256(token.encode("utf-8")).hexdigest()
        await self.cache.delete(f"pwreset:{digest}")
