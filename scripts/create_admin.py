import asyncio
import getpass
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.enum import Roles
from app.database.session import database_manager
from app.models.user import User
from app.repository.user import UserRepository
from app.schemas.user import UserCreationSchema
from app.services.auth import auth_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def create_admin(username: str, email: str, password: str) -> User:
    try:
        async with database_manager.session() as db:
            repository = UserRepository(db)
            normalized_email = email.strip().lower()
            existing_user = await repository.get_one_by(email=normalized_email)
            if existing_user is not None:
                if existing_user.role != Roles.ADMIN:
                    raise ValueError(
                        f"An account with email {normalized_email} already exists "
                        "and is not an administrator"
                    )
                logger.info("Admin user already exists %s", existing_user.email)
                return existing_user

            body = UserCreationSchema(
                username=username,
                email=normalized_email,
                password=password,
            )
            body.password = auth_service.get_password_hash(body.password)
            user = await repository.create_admin(body)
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
