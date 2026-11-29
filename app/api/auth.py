from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
    OAuth2PasswordRequestForm,
)
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger as log
from app.database.cash import get_redis # type: ignore
from app.database.session import get_db
from app.repository import user as repositories_users
from app.schemas.user import TokenSchema, UserCreationSchema, UserResponseSchema
from app.services.auth import auth_service

auth_router = APIRouter(prefix="/auth", tags=["auth"])
get_refresh_token = HTTPBearer()


@auth_router.post(
    "/signup", response_model=UserResponseSchema, status_code=status.HTTP_201_CREATED
)
async def signup(
    body: UserCreationSchema, request: Request, db: AsyncSession = Depends(get_db)
):
    exist_user = await repositories_users.get_user_by_email(body.email, db)
    if exist_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account already exists"
        )
    body.password = auth_service.get_password_hash(body.password)
    new_user = await repositories_users.create_user(body, db)
    log.info(f"User {new_user.email} created")
    return new_user


@auth_router.post("/login", response_model=TokenSchema)
async def login(
    body: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis), # type: ignore
):
    user = await repositories_users.get_user_by_email(body.username, db)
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
    access_token = await auth_service.create_access_token(email={"sub": user.email})
    refresh_token = await auth_service.create_refresh_token(email={"sub": user.email})
    await repositories_users.update_token(user, refresh_token, db, redis) # type: ignore
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@auth_router.get("/refresh_token", response_model=TokenSchema)
async def refresh_token(
    credentials: HTTPAuthorizationCredentials = Depends(get_refresh_token),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis), # type: ignore
):
    token = credentials.credentials
    email = await auth_service.decode_refresh_token(token)
    user = await repositories_users.get_user_by_email(email, db)
    stored_token = await redis.get(f"refresh_token:{email}") # type: ignore
    if user is None or stored_token != token:
        if user is not None:
            await repositories_users.update_token(user, None, db, redis) # type: ignore
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    access_token = await auth_service.create_access_token(email={"sub": email})
    new_refresh_token = await auth_service.create_refresh_token(email={"sub": email})
    await repositories_users.update_token(user, new_refresh_token, db, redis) # type: ignore
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }