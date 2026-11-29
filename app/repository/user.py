from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repository.base import BaseRepository
from app.schemas.user import UserCreationSchema


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        return await self.get_one_by(email=email)


async def get_user_by_email(email: str, db: AsyncSession) -> User | None:
    return await UserRepository(db).get_by_email(email)


async def create_user(body: UserCreationSchema, db: AsyncSession) -> User:
    user = User(
        username=body.username,
        email=body.email,
        hashed_password=body.password,
    )
    return await UserRepository(db).create(user)


async def update_token(user: User, token: str | None, db: AsyncSession) -> None:
    user.refresh_token = token  # type: ignore[attr-defined]
    await db.commit()