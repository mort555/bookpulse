from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger as log
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.repository.user import UserRepository
from app.schemas.user import UserCreationSchema, UserResponseSchema, UserUpdateSchema
from app.services.audit import write_audit_log
from app.services.auth import auth_service
from app.services.roles import admin_access

users_router = APIRouter(prefix="/users", tags=["users"])


@users_router.get("", response_model=list[UserResponseSchema])
async def list_users(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserResponseSchema, Depends(admin_access)],
) -> list[User]:
    return await UserRepository(db).get_all()


@users_router.post(
    "",
    response_model=UserResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    body: UserCreationSchema,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[UserResponseSchema, Depends(admin_access)],
) -> User:
    hashed_body = body.model_copy(
        update={"password": auth_service.get_password_hash(body.password)}
    )
    new_user = await UserRepository(db).create_user(hashed_body, db)
    await write_audit_log(
        db,
        action="user_create",
        entity="user",
        entity_id=new_user.id,
        user_id=user.id,
    )
    log.info(
        "user_create",
        actor_user_id=user.id,
        target_user_id=new_user.id,
    )
    return new_user


@users_router.patch("/{user_id}", response_model=UserResponseSchema)
async def update_user(
    user_id: int,
    body: UserUpdateSchema,
    db: Annotated[AsyncSession, Depends(get_db)],
    _admin: Annotated[UserResponseSchema, Depends(admin_access)],
    cache: Annotated[RedisClient, Depends(get_redis)],
) -> User:
    repository = UserRepository(db)
    user = await repository.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    old_email = user.email
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    updated_user = await repository.update(user)
    await cache.delete(f"user:{old_email}")
    await write_audit_log(
        db,
        action="user_update",
        entity="user",
        entity_id=updated_user.id,
        user_id=_admin.id,
        details={"updated_fields": list(body.model_dump(exclude_unset=True))},
    )
    log.info(
        "user_update",
        actor_user_id=_admin.id,
        target_user_id=updated_user.id,
        updated_fields=list(body.model_dump(exclude_unset=True)),
    )
    return updated_user


@users_router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def deactivate_user(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    _admin: Annotated[UserResponseSchema, Depends(admin_access)],
    cache: Annotated[RedisClient, Depends(get_redis)],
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
    await cache.delete(f"user:{user.email}")
    await auth_service.revoke_user_refresh_token(user.id, cache)
    await write_audit_log(
        db,
        action="user_deactivate",
        entity="user",
        entity_id=user.id,
        user_id=_admin.id,
    )
    log.info(
        "user_deactivate",
        actor_user_id=_admin.id,
        target_user_id=user.id,
    )
