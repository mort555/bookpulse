from datetime import UTC, datetime
from typing import Any

from app.core.enum import AuditAction
from app.database.base import Base
from app.models.audit_log import AuditLog
from app.repository.base import BaseRepository
from sqlalchemy import select


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog

    async def record_event(
        self,
        *,
        action: AuditAction,
        entity: Base,
        entity_id: int | None,
        user_id: int | None,
        details: dict[str, Any] | None = None,
    ) -> AuditLog:
        audit_log = AuditLog(
            action=action.value,
            entity=type(entity).__name__,
            entity_id=entity_id,
            user_id=user_id,
            details=details,
            created_at=datetime.now(UTC),
        )
        self.db.add(audit_log)
        await self.db.flush()
        return audit_log

    async def get_by_user(self, user_id: int) -> list[AuditLog]:
        return await self.get_all_by(user_id=user_id)

    async def get_by_entity(self, entity: str, entity_id: int) -> list[AuditLog]:
        statement = (
            select(AuditLog)
            .where(AuditLog.entity == entity, AuditLog.entity_id == entity_id)
            .order_by(AuditLog.created_at.desc())
        )
        result = await self.db.scalars(statement)
        return list(result.all())
