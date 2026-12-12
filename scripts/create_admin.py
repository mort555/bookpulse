import asyncio
import getpass
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database.session import database_manager
from app.models.user import User
from app.repository.user import UserRepository
from app.schemas.user import UserCreationSchema
from app.services.auth import auth_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def create_admin(username: str, email: str, password: str) -> User:
    body = UserCreationSchema(
        username=username,
        email=email,
        password=auth_service.get_password_hash(password),
    )
    try:
        async with database_manager.session() as db:
            user = await UserRepository(db).create_admin(body, db)
        logger.info("Created admin user %s", user.email)
        return user
    finally:
        await database_manager.close()


def main() -> None:
    username = input("Username: ")
    email = input("Email: ")
    password = getpass.getpass("Password: ")
    asyncio.run(
        create_admin(username, email, password),
        loop_factory=asyncio.SelectorEventLoop,
    )


if __name__ == "__main__":
    main()
