from hashlib import sha256
from typing import Annotated

from aiosmtplib.errors import SMTPException
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from fastapi_mail.errors import ConnectionErrors
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AccountAlreadyExistsError,
    AuthenticationError,
    InactiveAccountError,
)
from app.core.logging import logger as log
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.repository.user import UserRepository
from app.schemas.token import TokenSchema
from app.schemas.user import (
    ForgotPasswordSchema,
    ResetPasswordSchema,
    UserCreationSchema,
    UserLoginSchema,
    UserResponseSchema,
)
from app.services.audit import write_audit_log
from app.services.auth import auth_service
from app.services.email import EmailConfigurationError, send_password_reset_email
from app.services.rate_limit import consume_rate_limit, rate_limit_response

auth_router = APIRouter(prefix="/auth", tags=["auth"])
get_refresh_token = HTTPBearer(auto_error=False)
DbSessionDep = Annotated[AsyncSession, Depends(get_db)]
CacheDep = Annotated[RedisClient, Depends(get_redis)]
RefreshCredentialsDep = Annotated[
    HTTPAuthorizationCredentials | None, Depends(get_refresh_token)
]
CurrentUserDep = Annotated[UserResponseSchema, Depends(auth_service.authenticate_user)]
_LOGIN_LIMIT = 5
_LOGIN_WINDOW_MS = 15 * 60 * 1000


@auth_router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: UserCreationSchema, db: DbSessionDep) -> dict[str, str]:
    exist_user = await UserRepository(db).get_one_by(email=body.email)
    if exist_user:
        raise AccountAlreadyExistsError()
    body.password = auth_service.get_password_hash(body.password)
    new_user = await UserRepository(db).create_user(body, db)
    await write_audit_log(
        db,
        action="auth_signup",
        entity="user",
        entity_id=new_user.id,
        user_id=new_user.id,
    )
    log.info("auth_signup", user_id=new_user.id)
    return {"message": "user was successfully created"}


@auth_router.post("/login", response_model=TokenSchema)
async def login(
    body: UserLoginSchema,
    request: Request,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str] | JSONResponse:
    client_ip = request.client.host if request.client else "unknown"
    email = str(body.email).strip()
    email_hash = sha256(email.lower().encode("utf-8")).hexdigest()
    retry_after = await consume_rate_limit(
        cache,
        key=f"rate_limit:login:{client_ip}:{email_hash}",
        limit=_LOGIN_LIMIT,
        window_ms=_LOGIN_WINDOW_MS,
    )
    if retry_after is not None:
        await write_audit_log(
            db,
            action="rate_limit_exceeded",
            entity="auth",
            entity_id=None,
            user_id=None,
            details={
                "scope": "login",
                "client_ip": client_ip,
                "email_hash": email_hash,
                "limit": _LOGIN_LIMIT,
                "window_seconds": _LOGIN_WINDOW_MS // 1000,
                "retry_after": retry_after,
            },
        )
        return rate_limit_response(
            client_ip=client_ip,
            path=request.url.path,
            limit=_LOGIN_LIMIT,
            window_ms=_LOGIN_WINDOW_MS,
            retry_after=retry_after,
        )

    user = await UserRepository(db).get_one_by(email=email)
    if user is None:
        await write_audit_log(
            db,
            action="auth_login_failure",
            entity="auth",
            entity_id=None,
            user_id=None,
            details={
                "reason": "unknown_user",
                "client_ip": client_ip,
                "email_hash": email_hash,
            },
        )
        await db.commit()
        log.warning("auth_login_failure", reason="unknown_user")
        raise AuthenticationError(detail="Invalid email")
    if not user.is_active:
        await write_audit_log(
            db,
            action="auth_login_failure",
            entity="user",
            entity_id=user.id,
            user_id=None,
            details={"reason": "inactive_user"},
        )
        await db.commit()
        log.warning("auth_login_failure", reason="inactive_user", user_id=user.id)
        raise InactiveAccountError()
    if not auth_service.verify_password(body.password, user.hashed_password):
        await write_audit_log(
            db,
            action="auth_login_failure",
            entity="user",
            entity_id=user.id,
            user_id=None,
            details={"reason": "invalid_password"},
        )
        await db.commit()
        log.warning("auth_login_failure", reason="invalid_password", user_id=user.id)
        raise AuthenticationError(detail="Invalid password")
    # Generate JWT
    access_token = await auth_service.create_access_token(email=user.email)
    refresh_token = await auth_service.create_refresh_token(email=user.email)
    await auth_service.store_refresh_token(user.id, refresh_token, cache)
    await write_audit_log(
        db,
        action="auth_login_success",
        entity="user",
        entity_id=user.id,
        user_id=user.id,
    )
    log.info("auth_login_success", user_id=user.id)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@auth_router.post("/refresh", response_model=TokenSchema)
async def refresh_token(
    credentials: RefreshCredentialsDep,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    if credentials is None:
        raise AuthenticationError(detail="Invalid refresh token")
    token = credentials.credentials
    email, jti = await auth_service.decode_refresh_token(token)
    user: User | None = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid refresh token")
    if not user.is_active:
        await auth_service.consume_refresh_token(user.id, jti, cache)
        raise AuthenticationError(detail="Invalid refresh token")
    if not await auth_service.consume_refresh_token(user.id, jti, cache):
        raise AuthenticationError(detail="Invalid refresh token")

    access_token = await auth_service.create_access_token(email=email)
    new_refresh_token = await auth_service.create_refresh_token(email=email)
    await auth_service.store_refresh_token(user.id, new_refresh_token, cache)
    await write_audit_log(
        db,
        action="auth_refresh_success",
        entity="user",
        entity_id=user.id,
        user_id=user.id,
    )
    log.info("auth_refresh_success", user_id=user.id)
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    credentials: RefreshCredentialsDep,
    db: DbSessionDep,
    cache: CacheDep,
) -> None:
    if credentials is None:
        raise AuthenticationError(detail="Invalid refresh token")
    email, jti = await auth_service.decode_refresh_token(credentials.credentials)
    user = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid refresh token")
    await auth_service.logout(user.id, jti, cache)
    await write_audit_log(
        db,
        action="auth_logout",
        entity="user",
        entity_id=user.id,
        user_id=user.id,
    )
    log.info("auth_logout", user_id=user.id)


@auth_router.get("/me", response_model=UserResponseSchema)
async def get_me(
    current_user: CurrentUserDep,
) -> UserResponseSchema:
    return current_user


@auth_router.post("/password/forgot")
async def forgot_password(
    body: ForgotPasswordSchema,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    email = str(body.email).strip().lower()
    email_hash = sha256(email.encode("utf-8")).hexdigest()
    user = await UserRepository(db).get_one_by(email=email)

    await write_audit_log(
        db,
        action="password_reset_requested",
        entity="auth",
        entity_id=None,
        user_id=user.id if user is not None else None,
        details={"email_hash": email_hash},
    )

    if user is not None and user.is_active:
        token = await auth_service.create_password_reset_token(user.id, cache)
        try:
            await send_password_reset_email(user.email, user.username, token)
        except (
            ConnectionErrors,
            EmailConfigurationError,
            SMTPException,
        ) as error:
            await auth_service.delete_password_reset_token(token, cache)
            log.error(
                "password_reset_email_failed",
                user_id=user.id,
                error_type=type(error).__name__,
            )
        else:
            log.info("password_reset_email_sent", user_id=user.id)

    return {"message": "If the email is registered, a reset email will be sent."}


@auth_router.post("/password/reset")
async def reset_password(
    body: ResetPasswordSchema,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    user_id = await auth_service.consume_password_reset_token(body.token, cache)
    if user_id is None:
        raise AuthenticationError(detail="Invalid or expired reset token")

    user = await UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active:
        raise AuthenticationError(detail="Invalid or expired reset token")

    user.hashed_password = auth_service.get_password_hash(body.new_password)
    updated_user = await UserRepository(db).update(user)
    await cache.delete(f"user:{updated_user.email}")
    await auth_service.revoke_user_refresh_token(updated_user.id, cache)
    await write_audit_log(
        db,
        action="password_reset",
        entity="user",
        entity_id=updated_user.id,
        user_id=updated_user.id,
    )
    log.info("password_reset", user_id=updated_user.id)
    return {"message": "Password was reset successfully"}
