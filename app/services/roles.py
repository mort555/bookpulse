from collections.abc import Collection
from typing import Annotated

from app.core.auth_deps import get_current_user
from app.core.enum import Roles
from app.models.user import User
from fastapi import Depends, HTTPException, status


class RoleAccessService:
    def __init__(self, roles: Collection[Roles]) -> None:
        self.roles = frozenset(roles)

    async def __call__(
        self, current_user: Annotated[User, Depends(get_current_user)]
    ) -> User:
        if current_user.role not in self.roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for this role",
            )
        return current_user


all_roles_access = RoleAccessService([role for role in Roles])
admin_or_moderator = [Roles.ADMIN, Roles.MANAGER]
admin_or_moderator_access = RoleAccessService(admin_or_moderator)
admin_access = RoleAccessService([Roles.ADMIN])
