from collections.abc import Mapping

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = structlog.get_logger()


class AppException(Exception):
    """Base class for application exceptions."""

    label = "App Error"
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail = "An error occurred"

    def __init__(
        self,
        label: str | None = None,
        status_code: int | None = None,
        detail: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.label = label or self.__class__.label
        self.status_code = status_code or self.__class__.status_code
        self.detail = detail or self.__class__.detail
        self.headers = (
            headers if headers is not None else getattr(type(self), "headers", None)
        )
        super().__init__(self.detail)


class TooManyRequestsError(AppException):
    """Too many requests were made in a given amount of time."""

    label = "TOO_MANY_REQUESTS"
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    detail = "Too many requests"
    headers = {"Retry-After": "60"}  # Default retry after 60 seconds


class DatabaseError(AppException):
    """A database or data integrity failure."""

    label = "DATABASE_ERROR"
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail = "A database error occurred"


class EntityAlreadyExistsError(DatabaseError):
    """An entity already exists in the database."""

    label = "ENTITY_ALREADY_EXISTS"
    status_code = status.HTTP_409_CONFLICT
    detail = "Entity already exists"


class AuthenticationError(AppException):
    """Authentication credentials or token are invalid."""

    label = "AUTHENTICATION_ERROR"
    status_code = status.HTTP_401_UNAUTHORIZED
    detail = "Could not validate credentials"
    headers = {"WWW-Authenticate": "Bearer"}


class InvalidTokenScopeError(AuthenticationError):
    """A token was used for the wrong authentication flow."""

    label = "INVALID_TOKEN_SCOPE"
    detail = "Invalid scope for token"


class AccountAlreadyExistsError(AppException):
    """An account with the requested identifier already exists."""

    label = "ACCOUNT_ALREADY_EXISTS"
    status_code = status.HTTP_409_CONFLICT
    detail = "Account already exists"


class InactiveAccountError(AppException):
    """An inactive account cannot log in."""

    label = "INACTIVE_ACCOUNT"
    status_code = status.HTTP_403_FORBIDDEN
    detail = "User is banned and cannot log in"


class ServiceError(AppException):
    """An integration, queue, cache, or external service failure."""

    label = "SERVICE_ERROR"
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail = "Service error occurred"

class EmailServiceError(ServiceError):
    """An error occurred while sending an email."""

    label = "EMAIL_SERVICE_ERROR"
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail = "Failed to send email"

def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppException)
    async def app_exception_handler(
        request: Request, exc: AppException
    ) -> JSONResponse:
        logger.warning(
            "app_exception",
            label=exc.label,
            status_code=exc.status_code,
            detail=exc.detail,
            path=request.url.path,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.label,
                "detail": exc.detail,
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_exception_handler(
        request: Request, exc: SQLAlchemyError
    ) -> JSONResponse:
        logger.error(
            "sqlalchemy_error",
            error=str(exc),
            path=request.url.path,
        )
        return JSONResponse(
            status_code=DatabaseError.status_code,
            content={
                "error": DatabaseError.label,
                "detail": DatabaseError.detail,
            },
        )

    @app.exception_handler(RedisTimeoutError)
    @app.exception_handler(RedisError)
    async def redis_exception_handler(
        request: Request, exc: RedisError
    ) -> JSONResponse:
        logger.error(
            "redis_error",
            error=str(exc),
            path=request.url.path,
        )
        return JSONResponse(
            status_code=ServiceError.status_code,
            content={
                "error": ServiceError.label,
                "detail": ServiceError.detail,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": "VALIDATION_ERROR",
                "detail": exc.errors(),
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": "HTTP_ERROR",
                "detail": exc.detail,
            },
        )
