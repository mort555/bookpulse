from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
    OAuth2PasswordRequestForm,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger as log
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.repository.user import UserRepository, update_token
from app.schemas.user import TokenSchema, UserCreationSchema, UserResponseSchema
from app.services.auth import auth_service

auth_router = APIRouter(prefix="/auth", tags=["auth"])
get_refresh_token = HTTPBearer()
DbSessionDep = Annotated[AsyncSession, Depends(get_db)]
CacheDep = Annotated[RedisClient, Depends(get_redis)]
LoginFormDep = Annotated[OAuth2PasswordRequestForm, Depends()]
RefreshCredentialsDep = Annotated[
    HTTPAuthorizationCredentials, Depends(get_refresh_token)
]


@auth_router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: UserCreationSchema, db: DbSessionDep) -> dict[str, str]:
    exist_user = await UserRepository(db).get_one_by(email=body.email)
    if exist_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account already exists"
        )
    body.password = auth_service.get_password_hash(body.password)
    new_user = await UserRepository(db).create_user(body, db)
    log.info(f"User {new_user.email} created")
    return {"message": "user was successfully created"}


@auth_router.post("/login", response_model=TokenSchema)
async def login(
    body: LoginFormDep,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    user = await UserRepository(db).get_one_by(email=body.username)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email"
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is banned and cannot log in",
        )
    if not auth_service.verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password"
        )
    # Generate JWT
    access_token = await auth_service.create_access_token(email=user.email)
    refresh_token = await auth_service.create_refresh_token(email=user.email)
    await update_token(user.email, refresh_token, cache)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@auth_router.get("/refresh_token", response_model=TokenSchema)
async def refresh_token(
    credentials: RefreshCredentialsDep,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    token = credentials.credentials
    email = await auth_service.decode_refresh_token(token)
    user: User | None = await UserRepository(db).get_one_by(email=email)
    token_key = f"refresh_token:{email}"
    stored_token = await cache.get(token_key)
    if user is None or not user.is_active:
        await cache.delete(token_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    if stored_token != token.encode():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    access_token = await auth_service.create_access_token(email=email)
    new_refresh_token = await auth_service.create_refresh_token(email=email)
    await update_token(email, new_refresh_token, cache)
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


@auth_router.get("/me", response_model=UserResponseSchema)
async def get_me(
    current_user: Annotated[
        UserResponseSchema, Depends(auth_service.authenticate_user)
    ],
) -> UserResponseSchema:
    return current_user
