import asyncio

import pytest
from app.api.auth import login, refresh_token
from app.models.user import User
from app.repository import user as user_repository
from app.services.auth import auth_service
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials, OAuth2PasswordRequestForm


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.values[key] = value

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)

    async def expire(self, key: str, seconds: int) -> None:
        return None


class FakeDatabase:
    async def commit(self) -> None:
        return None


def create_user() -> User:
    return User(
        username="reader",
        email="reader@example.com",
        hashed_password=auth_service.get_password_hash("correct-password"),
        is_active=True,
    )


def test_login_and_refresh_token_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        user = create_user()
        redis = FakeRedis()
        db = FakeDatabase()

        async def get_user_by_email(email: str, _db: object) -> User | None:
            return user if email == user.email else None

        monkeypatch.setattr(user_repository, "get_user_by_email", get_user_by_email)

        tokens = await login(
            OAuth2PasswordRequestForm(
                username=user.email,
                password="correct-password",
            ),
            db,
            redis,
        )
        old_refresh_token = tokens["refresh_token"]
        assert redis.values[f"refresh_token:{user.email}"] == old_refresh_token

        rotated_tokens = await refresh_token(
            HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials=old_refresh_token,
            ),
            db,
            redis,
        )
        assert rotated_tokens["refresh_token"] != old_refresh_token
        assert (
            redis.values[f"refresh_token:{user.email}"]
            == rotated_tokens["refresh_token"]
        )

        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(
                HTTPAuthorizationCredentials(
                    scheme="Bearer",
                    credentials=old_refresh_token,
                ),
                db,
                redis,
            )
        assert exc_info.value.status_code == 401

    asyncio.run(run())


def test_authentication_user_cache_round_trip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        user = create_user()
        redis = FakeRedis()
        db = FakeDatabase()
        email = user.email
        token = await auth_service.create_access_token({"sub": email})

        async def get_user_by_email(_email: str, _db: object) -> User:
            return user

        monkeypatch.setattr(
            "app.services.auth.get_user_by_email",
            get_user_by_email,
        )

        first_user = await auth_service.authenticate_user(
            token,
            db,
            redis,
        )
        cached_user = await auth_service.authenticate_user(
            token,
            db,
            redis,
        )

        assert first_user.email == email
        assert cached_user.email == email

    asyncio.run(run())
