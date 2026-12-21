from datetime import UTC, datetime
from typing import Any

from app.models.audit_log import AuditLog
from sqlalchemy.ext.asyncio import AsyncSession


async def write_audit_log(
    db: AsyncSession,
    *,
    action: str,
    entity: str,
    entity_id: int | None,
    user_id: int | None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            details=details,
            created_at=datetime.now(UTC),
        )
    )
    await db.flush()
