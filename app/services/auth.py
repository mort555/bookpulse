import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any

from app.core.config import Settings, get_settings
from app.core.enum import TokenScope
from app.core.exceptions import AuthenticationError, InvalidTokenScopeError
from app.database.cache import RedisClient, get_redis, redis_manager
from app.database.session import get_db
from app.models.user import User
from app.repository.cache import CacheRepository
from app.schemas.user import UserResponseSchema
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession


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
    FORGOT_PASSWORD_TOKEN_EXPIRE_DAYS: int = settings.email_token_expire_days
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

    def get_sub(self, payload: dict[str, Any]) -> str:
        sub = payload.get("sub")
        if not isinstance(sub, str):
            raise AuthenticationError()
        return sub

    def get_jti(self, token: str) -> str:
        jti = jwt.get_unverified_claims(token).get("jti")
        if not isinstance(jti, str):
            raise AuthenticationError(detail="Invalid token")
        return jti

    async def create_access_token(self, email: str) -> str:
        return self._create_token(
            email=email,
            expires_delta=timedelta(minutes=self.ACCESS_TOKEN_EXPIRE_MINUTES),
            scope=TokenScope.ACCESS,
        )

    async def create_refresh_token(self, email: str) -> str:
        token = self._create_token(
            email=email,
            expires_delta=timedelta(days=self.REFRESH_TOKEN_EXPIRE_DAYS),
            scope=TokenScope.REFRESH,
        )
        jti = self.get_jti(token)
        async with redis_manager.session() as cache:
            await CacheRepository(cache).create(
                key=f"refresh:{email}:{jti}",
                value="1",
                ttl_seconds=self.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
            )
        return token

    async def create_password_reset_token(self, email: str) -> str:
        token = self._create_token(
            email=email,
            expires_delta=timedelta(days=self.FORGOT_PASSWORD_TOKEN_EXPIRE_DAYS),
            scope=TokenScope.FORGOT_PASSWORD,
        )
        jti = self.get_jti(token)
        async with redis_manager.session() as cache:
            await CacheRepository(cache).create(
                key=f"pwreset:{email}:{jti}",
                value=f"{sha256(token.encode('utf-8')).hexdigest()}",
                ttl_seconds=self.FORGOT_PASSWORD_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
            )
        return token

    async def update_refresh_token(self, email: str, old_token: str) -> str:
        new_token = await self.create_refresh_token(email=email)
        async with redis_manager.session() as cache:
            await CacheRepository(cache).delete_if_exists(
                f"refresh:{email}:{self.get_jti(old_token)}"
            )
        return new_token

    async def decode_password_reset_token(self, token: str) -> str:
        payload = self._decode_token(token, expected_scope=TokenScope.FORGOT_PASSWORD)
        async with redis_manager.session() as cache:
            key = f"pwreset:{self.get_sub(payload)}:{self.get_jti(token)}"
            if not await CacheRepository(cache).exists(key):
                raise AuthenticationError(detail="Invalid password reset token")
        return self.get_sub(payload)

    async def decode_refresh_token(self, token: str) -> str:
        payload = self._decode_token(token, expected_scope=TokenScope.REFRESH)
        async with redis_manager.session() as cache:
            key = f"refresh:{self.get_sub(payload)}:{self.get_jti(token)}"
            if not await CacheRepository(cache).exists(key):
                raise AuthenticationError(detail="Invalid refresh token")
        return self.get_sub(payload)

    async def decode_access_token(self, token: str) -> str:
        payload = self._decode_token(token, expected_scope=TokenScope.ACCESS)
        return self.get_sub(payload)

    async def revoke_refresh_token(self, email: str, jti: str) -> None:
        async with redis_manager.session() as cache:
            await CacheRepository(cache).delete_if_exists(f"refresh:{email}:{jti}")

    async def revoke_all_refresh_tokens(self, email: str) -> None:
        async with redis_manager.session() as cache:
            await CacheRepository(cache).delete_keys_by_pattern(f"refresh:{email}:*")

    async def revoke_all_password_reset_tokens(self, email: str) -> None:
        async with redis_manager.session() as cache:
            await CacheRepository(cache).delete_keys_by_pattern(f"pwreset:{email}:*")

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
        email = self.get_sub(payload)
        cache_key = f"user:{email}"
        cached_user = await cache.get(cache_key)

        if cached_user is not None:
            cached_schema = UserResponseSchema.model_validate_json(cached_user)
            user = User(**cached_schema.model_dump())
        else:
            from app.repository.user import UserRepository

            user = await UserRepository(db).get_one_by(email=email)
            if user is None:
                raise AuthenticationError()

            cached_schema = UserResponseSchema.model_validate(user)
            await cache.set(cache_key, cached_schema.model_dump_json(), ex=900)

        if not user.is_active:
            await cache.delete(cache_key)
            raise AuthenticationError()

        return user


auth_service = Auth()
