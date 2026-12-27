from hashlib import sha256
from typing import Annotated

from aiosmtplib.errors import SMTPException
from fastapi import APIRouter, Depends, Request, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from fastapi_mail.errors import ConnectionErrors
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enum import AuditAction
from app.core.exceptions import (
    AccountAlreadyExistsError,
    AuthenticationError,
    InactiveAccountError,
    TooManyRequestsError,
)
from app.core.logging import logger as log
from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.repository.audit_log import AuditLogRepository
from app.repository.rate_limit import RateLimitRepository
from app.repository.token import TokenRepository
from app.repository.user import UserRepository
from app.schemas.token import TokenSchema
from app.schemas.user import (
    ForgotPasswordSchema,
    ResetPasswordSchema,
    UserCreationSchema,
    UserLoginSchema,
    UserResponseSchema,
)
from app.services.auth import auth_service
from app.services.email import send_password_reset_email

auth_router = APIRouter(prefix="/auth", tags=["auth"])
get_refresh_token = HTTPBearer(auto_error=False)
DbSessionDep = Annotated[AsyncSession, Depends(get_db)]
CacheDep = Annotated[RedisClient, Depends(get_redis)]
RefreshCredentialsDep = Annotated[
    HTTPAuthorizationCredentials | None, Depends(get_refresh_token)
]
CurrentUserDep = Annotated[UserResponseSchema, Depends(auth_service.authenticate_user)]


async def _record_login_failure(
    db: AsyncSession,
    *,
    user: User | None,
    reason: str,
    client_ip: str,
    email_hash: str,
) -> None:
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_LOGIN_FAILURE,
        entity="user" if user is not None else "auth",
        entity_id=user.id if user is not None else None,
        user_id=user.id if user is not None else None,
        details={
            "reason": reason,
            "client_ip": client_ip,
            "email_hash": email_hash,
        },
    )
    await db.commit()


@auth_router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: UserCreationSchema, db: DbSessionDep) -> dict[str, str]:
    exist_user = await UserRepository(db).get_one_by(email=body.email)
    if exist_user:
        raise AccountAlreadyExistsError()
    body.password = auth_service.get_password_hash(body.password)
    new_user = await UserRepository(db).create_user(body)
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_SIGNUP,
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
) -> dict[str, str]:
    email = str(body.email).strip().lower()
    email_hash = sha256(email.encode("utf-8")).hexdigest()
    client_ip = request.client.host if request.client else "unknown"
    settings = get_settings()
    login_key = sha256(f"{email}\0{client_ip}".encode()).hexdigest()
    retry_after = await RateLimitRepository(cache).consume(
        f"rate_limit:sliding:login:{login_key}",
        limit=settings.login_attempt_limit,
        window_seconds=settings.login_attempt_window_seconds,
    )
    if retry_after is not None:
        raise TooManyRequestsError(headers={"Retry-After": str(retry_after)})

    user = await UserRepository(db).get_one_by(email=email)
    if user is None:
        await _record_login_failure(
            db,
            user=None,
            reason="unknown_user",
            client_ip=client_ip,
            email_hash=email_hash,
        )
        log.warning("auth_login_failure", reason="unknown_user")
        raise AuthenticationError(detail="Invalid email")
    if not user.is_active:
        await _record_login_failure(
            db,
            user=user,
            reason="inactive_user",
            client_ip=client_ip,
            email_hash=email_hash,
        )
        log.warning("auth_login_failure", reason="inactive_user", user_id=user.id)
        raise InactiveAccountError()
    if not auth_service.verify_password(body.password, user.hashed_password):
        await _record_login_failure(
            db,
            user=user,
            reason="invalid_password",
            client_ip=client_ip,
            email_hash=email_hash,
        )
        log.warning("auth_login_failure", reason="invalid_password", user_id=user.id)
        raise AuthenticationError(detail="Invalid password")
    # Generate JWT
    access_token = await auth_service.create_access_token(email=user.email)
    refresh_token = await auth_service.create_refresh_token(email=user.email)
    _, refresh_jti = await auth_service.decode_refresh_token(refresh_token)
    await TokenRepository(cache).store_refresh_jti(
        user.id,
        refresh_jti,
        ttl_seconds=auth_service.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_LOGIN_SUCCESS,
        entity="user",
        entity_id=user.id,
        user_id=user.id,
        details={"client_ip": client_ip},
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
    token_repository = TokenRepository(cache)
    user: User | None = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid refresh token")
    if not user.is_active:
        await token_repository.consume_refresh_jti(user.id, jti)
        raise AuthenticationError(detail="Invalid refresh token")

    access_token = await auth_service.create_access_token(email=email)
    new_refresh_token = await auth_service.create_refresh_token(email=email)
    _, new_refresh_jti = await auth_service.decode_refresh_token(new_refresh_token)
    if not await token_repository.rotate_refresh_jti(
        user.id,
        jti,
        new_refresh_jti,
        ttl_seconds=auth_service.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    ):
        raise AuthenticationError(detail="Invalid refresh token")
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_REFRESH_SUCCESS,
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
    if not await TokenRepository(cache).consume_refresh_jti(user.id, jti):
        raise AuthenticationError(detail="Invalid refresh token")
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_LOGOUT,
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

    await AuditLogRepository(db).record_event(
        action=AuditAction.PASSWORD_RESET_REQUESTED,
        entity="auth",
        entity_id=None,
        user_id=user.id if user is not None else None,
        details={"email_hash": email_hash},
    )

    if user is not None and user.is_active:
        token = await TokenRepository(cache).create_password_reset_token(user.id)
        try:
            await send_password_reset_email(user.email, user.username, token)
        except (ConnectionErrors, SMTPException) as error:
            await TokenRepository(cache).delete_password_reset_token(token)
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
    token_repository = TokenRepository(cache)
    user_id = await token_repository.consume_password_reset_token(body.token)
    if user_id is None:
        raise AuthenticationError(detail="Invalid or expired reset token")

    user = await UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active:
        raise AuthenticationError(detail="Invalid or expired reset token")

    user.hashed_password = auth_service.get_password_hash(body.new_password)
    updated_user = await UserRepository(db).update(user)
    await AuditLogRepository(db).record_event(
        action=AuditAction.PASSWORD_RESET,
        entity="user",
        entity_id=updated_user.id,
        user_id=updated_user.id,
    )
    await db.commit()
    await cache.delete(f"user:{updated_user.email}")
    await token_repository.revoke_current_refresh_jti(updated_user.id)
    log.info("password_reset", user_id=updated_user.id)
    return {"message": "Password was reset successfully"}
