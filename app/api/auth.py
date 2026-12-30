from aiosmtplib.errors import SMTPException
from fastapi import APIRouter, Request, status
from fastapi_mail.errors import ConnectionErrors
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    CacheDep,
    CurrentUserDep,
    DbSessionDep,
    RefreshCredentialsDep,
)
from app.core.config import get_settings
from app.core.enum import AuditAction
from app.core.exceptions import (
    AccountAlreadyExistsError,
    AuthenticationError,
    EmailServiceError,
    InactiveAccountError,
)
from app.models.user import User
from app.repository.audit_log import AuditLogRepository
from app.repository.cache import CacheRepository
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
from app.utils.rate_limiter import rate_limit_decorator

auth_router = APIRouter(prefix="/auth", tags=["auth"])


@auth_router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: UserCreationSchema, db: DbSessionDep) -> dict[str, str]:
    exist_user = await UserRepository(db).get_one_by(email=body.email)
    if exist_user:
        raise AccountAlreadyExistsError()
    body.password = auth_service.get_password_hash(body.password)
    await UserRepository(db).create_user(body)
    await db.commit()
    return {"message": "user was successfully created"}


@auth_router.post("/login", response_model=TokenSchema)
@rate_limit_decorator(
    attempts_cache=get_settings().login_attempts_cache,
    max_attempts=get_settings().login_attempt_limit,
    window_seconds=get_settings().login_attempt_window_seconds,
    error_message="Забагато спроб входу. Спробуйте пізніше.",
)
async def login(
    body: UserLoginSchema,
    request: Request,
    db: DbSessionDep,
) -> dict[str, str]:
    email = str(body.email).strip().lower()
    client_ip = request.client.host if request.client else "unknown"

    user = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid email")
    if not user.is_active:
        raise InactiveAccountError()
    if not auth_service.verify_password(body.password, user.hashed_password):
        raise AuthenticationError(detail="Invalid password")
    # Generate JWT
    access_token = await auth_service.create_access_token(email=user.email)
    refresh_token = await auth_service.create_refresh_token(email=user.email)
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_LOGIN_SUCCESS,
        entity=user,
        entity_id=user.id,
        user_id=user.id,
        details={"client_ip": client_ip},
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@auth_router.post("/refresh", response_model=TokenSchema)
async def refresh_token(
    request: Request,
    credentials: RefreshCredentialsDep,
    db: DbSessionDep,
) -> dict[str, str]:
    if credentials is None:
        raise AuthenticationError(detail="Invalid refresh token")
    token = credentials.credentials
    email = await auth_service.decode_refresh_token(token)
    user: User | None = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid refresh token")
    if not user.is_active:
        raise AuthenticationError(detail="Invalid refresh token")

    new_refresh_token = await auth_service.update_refresh_token(email, token)
    access_token = await auth_service.create_access_token(email=email)

    client_ip = client_ip = request.client.host if request.client else "unknown"
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_REFRESH_SUCCESS,
        entity=user,
        entity_id=user.id,
        user_id=user.id,
        details={"client_ip": client_ip},
    )
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    credentials: RefreshCredentialsDep,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    if credentials is None:
        raise AuthenticationError(detail="Invalid refresh token")
    email = await auth_service.decode_refresh_token(credentials.credentials)
    jti = auth_service.get_jti(credentials.credentials)
    if not await CacheRepository(cache).delete_if_exists(f"refresh:{email}:{jti}"):
        raise AuthenticationError(detail="Invalid refresh token")
    user = await UserRepository(db).get_one_by(email=email)
    if user is None:
        raise AuthenticationError(detail="Invalid refresh token")
    client_ip = request.client.host if request.client else "unknown"
    await AuditLogRepository(db).record_event(
        action=AuditAction.AUTH_LOGOUT,
        entity=user,
        entity_id=user.id,
        user_id=user.id,
        details={"client_ip": client_ip},
    )
    return {"message": "Logged out successfully"}


@auth_router.get("/me", response_model=UserResponseSchema)
async def get_me(
    current_user: CurrentUserDep,
) -> User:
    return current_user


@auth_router.post("/password/forgot")
async def forgot_password(
    request: Request,
    body: ForgotPasswordSchema,
    db: DbSessionDep,
) -> dict[str, str]:
    email = str(body.email).strip().lower()
    user = await UserRepository(db).get_one_by(email=email)
    if user is None or not user.is_active:
        raise InactiveAccountError()
    
    client_ip = request.client.host if request.client else "unknown"
    await AuditLogRepository(db).record_event(
        action=AuditAction.PASSWORD_RESET_REQUESTED,
        entity=user,
        entity_id=None,
        user_id=user.id if user is not None else None,
        details={"client_ip": client_ip}
    )
    token = await auth_service.create_password_reset_token(email=email)
    sent = await send_password_reset_email(user.email, user.username, token)
    if not sent:
        await auth_service.revoke_all_password_reset_tokens(email=user.email)
        raise EmailServiceError(detail="Failed to send password reset email")

    return {"message": "If the email is registered, a reset email will be sent."}


@auth_router.post("/password/reset")
async def reset_password(
    body: ResetPasswordSchema,
    db: DbSessionDep,
    cache: CacheDep,
) -> dict[str, str]:
    email = await auth_service.decode_password_reset_token(body.token)
    await auth_service.revoke_all_password_reset_tokens(email=email)

    user = await UserRepository(db).get_one_by(email=email)
    if user is None or not user.is_active:
        raise AuthenticationError(detail="Invalid or expired reset token")

    user.hashed_password = auth_service.get_password_hash(body.new_password)
    updated_user = await UserRepository(db).update(user)
    await AuditLogRepository(db).record_event(
        action=AuditAction.PASSWORD_RESET,
        entity=updated_user,
        entity_id=updated_user.id,
        user_id=updated_user.id,
    )
    await CacheRepository(cache).delete_if_exists(f"user:{updated_user.email}")
    await auth_service.revoke_all_refresh_tokens(email=updated_user.email)
    await db.commit()
    return {"message": "Password was reset successfully"}
