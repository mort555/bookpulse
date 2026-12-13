from app.core.config import get_settings
from app.core.enum import Roles
from app.database.cache import RedisClient
from app.models.user import User
from app.repository.base import BaseRepository
from app.schemas.user import UserCreationSchema
from sqlalchemy.ext.asyncio import AsyncSession


class UserRepository(BaseRepository[User]):
    model = User

    async def create_user(self, body: UserCreationSchema, db: AsyncSession) -> User:
        user = User(
            username=body.username,
            email=body.email,
            hashed_password=body.password,
            role=Roles.VIEWER,
        )
        return await UserRepository(db).create(user)

    async def create_admin(self, body: UserCreationSchema, db: AsyncSession) -> User:
        user = User(
            username=body.username,
            email=body.email,
            hashed_password=body.password,
            role=Roles.ADMIN,
        )
        return await UserRepository(db).create(user)


async def update_token(
    email: str,
    token: str,
    cache: RedisClient,
) -> None:
    ttl = get_settings().refresh_token_expire_days * 24 * 60 * 60
    await cache.set(f"refresh_token:{email}", token, ex=ttl)
