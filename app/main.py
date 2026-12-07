from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse, Response

from app.api import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.cash import close_redis, create_redis_client  # type: ignore
from app.database.session import engine
from app.middlewares import setup_middlewares

configure_logging()

settings = get_settings()
logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    async_redis_client = create_redis_client()  # type: ignore
    application.state.redis = async_redis_client
    logger.info("application_started")

    try:
        yield
    finally:
        await close_redis(async_redis_client)
        await engine.dispose()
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
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

        redis_client = getattr(app.state, "redis", None)
        if redis_client is not None:
            await redis_client.ping()
    except (SQLAlchemyError, RedisError, OSError):
        logger.warning("health_check_failed")
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable"},
        )

    return JSONResponse(
        status_code=200,
        content={"status": "ok"},
    )
