from fastapi import APIRouter

from app.api.auth import auth_router

api_router = APIRouter()

api_router.include_router(auth_router)

# Явно експортуємо для лінтерів:
__all__ = ["api_router"]
