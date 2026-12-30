from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.cache import RedisClient, get_redis
from app.database.session import get_db
from app.models.user import User
from app.services.auth import auth_service

get_refresh_token = HTTPBearer(auto_error=False)
DbSessionDep = Annotated[AsyncSession, Depends(get_db)]
CacheDep = Annotated[RedisClient, Depends(get_redis)]
RefreshCredentialsDep = Annotated[
    HTTPAuthorizationCredentials | None, Depends(get_refresh_token)
]
CurrentUserDep = Annotated[User, Depends(auth_service.authenticate_user)]
