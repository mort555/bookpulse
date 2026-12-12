from collections.abc import Collection
from typing import Annotated

from app.core.enum import Roles
from app.schemas.user import UserResponseSchema
from app.services.auth import auth_service
from fastapi import Depends, HTTPException, status


class RoleAccessService:
    def __init__(self, roles: Collection[Roles]) -> None:
        self.roles = frozenset(roles)

    async def __call__(
        self,
        current_user: Annotated[
            UserResponseSchema, Depends(auth_service.authenticate_user)
        ],
    ) -> UserResponseSchema:
        if current_user.role not in self.roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for this role",
            )
        return current_user


all_roles_access = RoleAccessService([role for role in Roles])
admin_or_manager_roles = [Roles.ADMIN, Roles.MANAGER]
admin_or_manager_access = RoleAccessService(admin_or_manager_roles)
admin_access = RoleAccessService([Roles.ADMIN])
