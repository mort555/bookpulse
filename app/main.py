from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse, Response

from app.api import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.cache import redis_manager
from app.database.session import database_manager
from app.middlewares import setup_middlewares

configure_logging()

settings = get_settings()
logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("application_started")

    try:
        await redis_manager.is_connected()
        await database_manager.is_connected()
        yield
    finally:
        try:
            await redis_manager.close()
        finally:
            try:
                await database_manager.close()
            finally:
                logger.info("application_stopped")


app = FastAPI(
    title="BookPulse",
    debug=settings.debug,
    lifespan=lifespan,
)

register_exception_handlers(app)
setup_middlewares(app)
app.include_router(api_router)


@app.get("/health")
async def health() -> Response:
    db_status = "ok"
    redis_status = "ok"

    try:
        await database_manager.is_connected()
    except (SQLAlchemyError, OSError):
        db_status = "unavailable"

    try:
        await redis_manager.is_connected()
    except (RedisError, OSError):
        redis_status = "unavailable"

    status_code = 200 if db_status == "ok" and redis_status == "ok" else 503
    status = "ok" if status_code == 200 else "unavailable"
    if status_code == 503:
        logger.warning("health_check_failed", db=db_status, redis=redis_status)

    return JSONResponse(
        status_code=status_code,
        content={"status": status, "db": db_status, "redis": redis_status},
    )
