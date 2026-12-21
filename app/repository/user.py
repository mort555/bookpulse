from app.core.enum import Roles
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
