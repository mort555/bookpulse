from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.auth_deps import DbSessionDep
from app.models.user import User
from app.repository.user import UserRepository
from app.schemas.user import UserCreationSchema, UserResponseSchema, UserUpdateSchema
from app.services.auth import auth_service
from app.services.roles import admin_access, admin_or_moderator_access

users_router = APIRouter(prefix="/users", tags=["users"])
AdminAccessDep = Annotated[User, Depends(admin_access)]
AdminOrModeratorAccessDep = Annotated[User, Depends(admin_or_moderator_access)]


@users_router.get("", response_model=list[UserResponseSchema])
async def list_users(
    db: DbSessionDep, _manager_or_admin: AdminOrModeratorAccessDep
) -> list[User]:
    return await UserRepository(db).get_all()


@users_router.post(
    "",
    response_model=UserResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    body: UserCreationSchema,
    db: DbSessionDep,
    _manager_or_admin: AdminOrModeratorAccessDep,
) -> User:
    hashed_body = body.model_copy(
        update={"password": auth_service.get_password_hash(body.password)}
    )
    return await UserRepository(db).create_user(hashed_body, db)


@users_router.patch("/{user_id}", response_model=UserResponseSchema)
async def update_user(
    user_id: int,
    body: UserUpdateSchema,
    db: DbSessionDep,
    _admin: AdminAccessDep,
) -> User:
    repository = UserRepository(db)
    user = await repository.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    return await repository.update(user)


@users_router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def deactivate_user(
    user_id: int,
    db: DbSessionDep,
    _admin: AdminAccessDep,
) -> None:
    repository = UserRepository(db)
    user = await repository.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    user.is_active = False
    await repository.update(user)
