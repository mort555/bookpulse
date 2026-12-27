from app.core.enum import Roles
from app.models.user import User
from app.repository.base import BaseRepository
from app.schemas.user import UserCreationSchema


class UserRepository(BaseRepository[User]):
    model = User

    async def create_user(self, body: UserCreationSchema) -> User:
        user = User(
            username=body.username,
            email=body.email,
            hashed_password=body.password,
            role=Roles.VIEWER,
        )
        return await self.create(user)

    async def create_admin(self, body: UserCreationSchema) -> User:
        user = User(
            username=body.username,
            email=body.email,
            hashed_password=body.password,
            role=Roles.ADMIN,
        )
        return await self.create(user)
