import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from app.core.config import Settings, get_settings
from app.core.enum import TokenScope
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.schemas.user import UserResponseSchema
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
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
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    settings: Settings = get_settings()
    SECRET_KEY: str = settings.jwt_secret_key
    ALGORITHM: str = settings.jwt_algorithm
    ACCESS_TOKEN_EXPIRE_MINUTES: int = settings.access_token_expire_minutes
    REFRESH_TOKEN_EXPIRE_DAYS: int = settings.refresh_token_expire_days
    EMAIL_TOKEN_EXPIRE_DAYS: int = settings.email_token_expire_days
    oauth2_scheme: OAuth2PasswordBearer = OAuth2PasswordBearer(
        tokenUrl="api/auth/login"
    )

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
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid scope for token",
                )
            return payload
        except JWTError as err:
            raise self.credentials_exception from err

    def _get_sub(self, payload: dict[str, Any]) -> str:
        sub = payload.get("sub")
        if not isinstance(sub, str):
            raise self.credentials_exception
        return sub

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

    async def decode_refresh_token(self, refresh_token: str) -> str:
        payload = self._decode_token(refresh_token, expected_scope=TokenScope.REFRESH)
        return self._get_sub(payload)

    async def decode_access_token(self, access_token: str) -> str:
        payload = self._decode_token(access_token, expected_scope=TokenScope.ACCESS)
        return self._get_sub(payload)

    async def authenticate_user(
        self,
        token: Annotated[str, Depends(oauth2_scheme)],
        db: Annotated[AsyncSession, Depends(get_db)],
        cache: Annotated[RedisClient, Depends(get_redis)],
    ) -> User:
        email = await self.decode_access_token(token)
        cache_key = f"user:{email}"
        cached_user = await cache.get(cache_key)

        if cached_user is not None:
            cached_schema = UserResponseSchema.model_validate_json(cached_user)
            user = User(**cached_schema.model_dump())
        else:
            from app.repository.user import UserRepository

            db_user = await UserRepository(db).get_one_by(email=email)
            if db_user is None:
                raise self.credentials_exception
            user = db_user

            cached_schema = UserResponseSchema.model_validate(user)
            await cache.set(cache_key, cached_schema.model_dump_json(), ex=900)

        if not user.is_active:
            await cache.delete(cache_key)
            raise self.credentials_exception

        return user


auth_service = Auth()
