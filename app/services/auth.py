import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any, Protocol, cast

from app.core.config import Settings, get_settings
from app.core.enum import TokenScope
from app.core.exceptions import AuthenticationError, InvalidTokenScopeError
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.schemas.user import UserResponseSchema
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

_CONSUME_REFRESH_TOKEN_SCRIPT = """
local token_key = KEYS[1]
local current_key = KEYS[2]
local jti = ARGV[1]

if redis.call("GET", current_key) ~= jti then
    return 0
end

if redis.call("DEL", token_key) == 0 then
    return 0
end

redis.call("DEL", current_key)
return 1
"""

_STORE_REFRESH_TOKEN_SCRIPT = """
local current_key = KEYS[1]
local jti = ARGV[1]
local token_key_prefix = ARGV[2]
local ttl = tonumber(ARGV[3])
local previous_jti = redis.call("GET", current_key)

if previous_jti and previous_jti ~= jti then
    redis.call("DEL", token_key_prefix .. previous_jti)
end

redis.call("SET", token_key_prefix .. jti, "1", "EX", ttl)
redis.call("SET", current_key, jti, "EX", ttl)
return 1
"""

_REVOKE_CURRENT_REFRESH_TOKEN_SCRIPT = """
local current_key = KEYS[1]
local jti = redis.call("GET", current_key)

if not jti then
    return 0
end

redis.call("DEL", ARGV[1] .. jti)
redis.call("DEL", current_key)
return 1
"""

_CONSUME_PASSWORD_RESET_TOKEN_SCRIPT = """
local user_id = redis.call("GET", KEYS[1])

if not user_id then
    return nil
end

redis.call("DEL", KEYS[1])
return user_id
"""

_PASSWORD_RESET_TOKEN_TTL_SECONDS = 30 * 60


class _RedisEvalClient(Protocol):
    async def eval(
        self, script: str, numkeys: int, *keys_and_args: str | int
    ) -> int | bytes | None: ...


class Auth:
    pwd_context: CryptContext = CryptContext(
        schemes=["argon2"],
        deprecated="auto",
        argon2__type="ID",
        argon2__memory_cost=65536,
        argon2__time_cost=3,
        argon2__parallelism=4,
        argon2__digest_size=32,
        argon2__salt_size=16,
    )
    settings: Settings = get_settings()
    SECRET_KEY: str = settings.jwt_secret_key
    ALGORITHM: str = settings.jwt_algorithm
    ACCESS_TOKEN_EXPIRE_MINUTES: int = settings.access_token_expire_minutes
    REFRESH_TOKEN_EXPIRE_DAYS: int = settings.refresh_token_expire_days
    EMAIL_TOKEN_EXPIRE_DAYS: int = settings.email_token_expire_days
    access_token_scheme: HTTPBearer = HTTPBearer(auto_error=False)

    def verify_password(self, plan_password: str, hashed_password: str) -> bool:
        return self.pwd_context.verify(plan_password, hashed_password)

    def get_password_hash(self, password: str) -> str:
        return self.pwd_context.hash(password)

    def _create_token(
        self, email: str, expires_delta: timedelta, scope: TokenScope
    ) -> str:
        to_encode: dict[str, Any] = {}
        expire = datetime.now(UTC) + expires_delta
        to_encode.update(
            {
                "iat": datetime.now(UTC),
                "exp": expire,
                "scope": scope,
                "sub": email,
            }
        )
        to_encode["jti"] = secrets.token_urlsafe(16)
        return jwt.encode(to_encode, self.SECRET_KEY, algorithm=self.ALGORITHM)

    def _decode_token(
        self, token: str, expected_scope: str | None = None
    ) -> dict[str, Any]:
        try:
            payload = jwt.decode(token, self.SECRET_KEY, algorithms=[self.ALGORITHM])
            if expected_scope and payload.get("scope") != expected_scope:
                raise InvalidTokenScopeError()
            return payload
        except JWTError as err:
            raise AuthenticationError() from err

    def _get_sub(self, payload: dict[str, Any]) -> str:
        sub = payload.get("sub")
        if not isinstance(sub, str):
            raise AuthenticationError()
        return sub

    def _get_jti(self, payload: dict[str, Any]) -> str:
        jti = payload.get("jti")
        if not isinstance(jti, str):
            raise AuthenticationError()
        return jti

    async def create_access_token(self, email: str) -> str:
        return self._create_token(
            email=email,
            expires_delta=timedelta(minutes=self.ACCESS_TOKEN_EXPIRE_MINUTES),
            scope=TokenScope.ACCESS,
        )

    async def create_refresh_token(self, email: str) -> str:
        return self._create_token(
            email=email,
            expires_delta=timedelta(days=self.REFRESH_TOKEN_EXPIRE_DAYS),
            scope=TokenScope.REFRESH,
        )

    async def create_email_token(self, email: str) -> str:
        return self._create_token(
            email=email,
            expires_delta=timedelta(days=self.EMAIL_TOKEN_EXPIRE_DAYS),
            scope=TokenScope.EMAIL,
        )

    async def create_password_reset_token(
        self, user_id: int, cache: RedisClient
    ) -> str:
        token = secrets.token_urlsafe(32)
        digest = sha256(token.encode("utf-8")).hexdigest()
        await cache.set(
            f"pwreset:{digest}",
            str(user_id),
            ex=_PASSWORD_RESET_TOKEN_TTL_SECONDS,
        )
        return token

    async def consume_password_reset_token(
        self, token: str, cache: RedisClient
    ) -> int | None:
        digest = sha256(token.encode("utf-8")).hexdigest()
        eval_client = cast(_RedisEvalClient, cache)
        result = await eval_client.eval(
            _CONSUME_PASSWORD_RESET_TOKEN_SCRIPT,
            1,
            f"pwreset:{digest}",
        )
        if result is None:
            return None
        return int(result)

    async def delete_password_reset_token(self, token: str, cache: RedisClient) -> None:
        digest = sha256(token.encode("utf-8")).hexdigest()
        await cache.delete(f"pwreset:{digest}")

    async def decode_email_token(self, token: str) -> str:
        payload = self._decode_token(token, expected_scope="email_token")
        return self._get_sub(payload)

    async def decode_refresh_token(self, refresh_token: str) -> tuple[str, str]:
        payload = self._decode_token(refresh_token, expected_scope=TokenScope.REFRESH)
        return self._get_sub(payload), self._get_jti(payload)

    async def decode_access_token(self, access_token: str) -> str:
        payload = self._decode_token(access_token, expected_scope=TokenScope.ACCESS)
        return self._get_sub(payload)

    async def store_refresh_token(
        self, user_id: int, token: str, cache: RedisClient
    ) -> None:
        payload = self._decode_token(token, expected_scope=TokenScope.REFRESH)
        jti = self._get_jti(payload)
        ttl = self.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60
        eval_client = cast(_RedisEvalClient, cache)
        await eval_client.eval(
            _STORE_REFRESH_TOKEN_SCRIPT,
            1,
            f"refresh_current:{user_id}",
            jti,
            f"refresh:{user_id}:",
            ttl,
        )

    async def consume_refresh_token(
        self, user_id: int, jti: str, cache: RedisClient
    ) -> bool:
        eval_client = cast(_RedisEvalClient, cache)
        result = await eval_client.eval(
            _CONSUME_REFRESH_TOKEN_SCRIPT,
            2,
            f"refresh:{user_id}:{jti}",
            f"refresh_current:{user_id}",
            jti,
        )
        return result is not None and bool(int(result))

    async def revoke_user_refresh_token(self, user_id: int, cache: RedisClient) -> None:
        eval_client = cast(_RedisEvalClient, cache)
        await eval_client.eval(
            _REVOKE_CURRENT_REFRESH_TOKEN_SCRIPT,
            1,
            f"refresh_current:{user_id}",
            f"refresh:{user_id}:",
        )

    async def logout(self, user_id: int, jti: str, cache: RedisClient) -> None:
        if not await self.consume_refresh_token(user_id, jti, cache):
            raise AuthenticationError(detail="Invalid refresh token")

    async def authenticate_user(
        self,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(access_token_scheme)
        ],
        db: Annotated[AsyncSession, Depends(get_db)],
        cache: Annotated[RedisClient, Depends(get_redis)],
    ) -> User:
        if credentials is None:
            raise AuthenticationError()
        token = credentials.credentials
        payload = self._decode_token(token, expected_scope=TokenScope.ACCESS)
        jti = payload.get("jti")
        if not isinstance(jti, str):
            raise AuthenticationError()
        if await cache.get(f"revoked_access_token:{jti}") is not None:
            raise AuthenticationError()
        email = self._get_sub(payload)
        cache_key = f"user:{email}"
        cached_user = await cache.get(cache_key)

        if cached_user is not None:
            cached_schema = UserResponseSchema.model_validate_json(cached_user)
            user = User(**cached_schema.model_dump())
        else:
            from app.repository.user import UserRepository

            db_user = await UserRepository(db).get_one_by(email=email)
            if db_user is None:
                raise AuthenticationError()
            user = db_user

            cached_schema = UserResponseSchema.model_validate(user)
            await cache.set(cache_key, cached_schema.model_dump_json(), ex=900)

        if not user.is_active:
            await cache.delete(cache_key)
            raise AuthenticationError()

        return user


auth_service = Auth()
