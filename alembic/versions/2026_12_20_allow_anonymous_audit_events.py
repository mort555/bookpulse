"""Allow audit events without a target entity."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ac7914e5c202"
down_revision: str | Sequence[str] | None = "9b63781d760e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "audit_logs",
        "entity_id",
        existing_type=sa.Integer(),
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "audit_logs",
        "entity_id",
        existing_type=sa.Integer(),
        nullable=False,
    )
