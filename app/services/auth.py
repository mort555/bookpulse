import base64
import pickle
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from app.core.config import Settings, get_settings
from app.core.enum import TokenScope
from app.database.cash import get_redis  # type: ignore
from app.database.session import get_db
from app.models.user import User
from app.repository.user import get_user_by_email
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from redis.asyncio import Redis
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
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise self.credentials_exception
        return subject

    async def decode_refresh_token(self, refresh_token: str) -> str:
        payload = self._decode_token(refresh_token, expected_scope=TokenScope.REFRESH)
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise self.credentials_exception
        return subject

    async def decode_access_token(self, access_token: str) -> str:
        payload = self._decode_token(access_token, expected_scope=TokenScope.ACCESS)
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise self.credentials_exception
        return subject

    async def authenticate_user(
        self,
        token: Annotated[str, Depends(oauth2_scheme)],
        db: Annotated[AsyncSession, Depends(get_db)],
        redis: Redis = Depends(get_redis),  # type: ignore[type-arg]  # noqa: B008
    ) -> User:
        try:
            payload = jwt.decode(token, self.SECRET_KEY, algorithms=[self.ALGORITHM])
            if payload["scope"] == "access_token":
                email = payload["sub"]
                if email is None:
                    raise self.credentials_exception
            else:
                raise self.credentials_exception
        except JWTError as err:
            raise self.credentials_exception from err
        user = await redis.get(f"user:{email}")  # type: ignore
        if user is None:
            user = await get_user_by_email(email, db)
            if user is None:
                raise self.credentials_exception
            cached_user = base64.b64encode(pickle.dumps(user)).decode("ascii")
            await redis.set(f"user:{email}", cached_user)
            await redis.expire(f"user:{email}", 900)
        else:
            user = pickle.loads(base64.b64decode(user))  # type: ignore

        return user


auth_service = Auth()
