import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Protocol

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

    async def decode_email_token(self, token: str) -> str:
        payload = self._decode_token(token, expected_scope="email_token")
        return self._get_sub(payload)

    async def decode_refresh_token(self, refresh_token: str) -> tuple[str, str]:
        payload = self._decode_token(refresh_token, expected_scope=TokenScope.REFRESH)
        return self._get_sub(payload), self._get_jti(payload)

    async def decode_access_token(self, access_token: str) -> str:
        payload = self._decode_token(access_token, expected_scope=TokenScope.ACCESS)
        return self._get_sub(payload)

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
