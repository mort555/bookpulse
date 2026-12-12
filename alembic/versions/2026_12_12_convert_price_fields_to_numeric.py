"""convert price fields to numeric

Revision ID: 9b63781d760e
Revises: f80864e21a3e
Create Date: 2026-12-12 21:07:01.277754

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b63781d760e"
down_revision: str | Sequence[str] | None = "f80864e21a3e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    for column in ("price_incl_tax", "price_excl_tax", "tax"):
        op.alter_column(
            "market_prices",
            column,
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=10, scale=2),
            existing_nullable=False,
            postgresql_using=f"{column}::numeric(10, 2)",
        )

    op.alter_column(
        "supplier_prices",
        "purchase_price",
        existing_type=sa.Float(),
        type_=sa.Numeric(precision=10, scale=2),
        existing_nullable=False,
        postgresql_using="purchase_price::numeric(10, 2)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "supplier_prices",
        "purchase_price",
        existing_type=sa.Numeric(precision=10, scale=2),
        type_=sa.Float(),
        existing_nullable=False,
        postgresql_using="purchase_price::double precision",
    )

    for column in ("price_incl_tax", "price_excl_tax", "tax"):
        op.alter_column(
            "market_prices",
            column,
            existing_type=sa.Numeric(precision=10, scale=2),
            type_=sa.Float(),
            existing_nullable=False,
            postgresql_using=f"{column}::double precision",
        )
