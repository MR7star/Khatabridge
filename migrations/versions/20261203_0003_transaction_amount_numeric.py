"""Convert transaction amounts to fixed-precision numeric storage.

Revision ID: 20261203_0003
Revises: 20261203_0002
Create Date: 2026-12-03

Existing PostgreSQL float values are cast to NUMERIC and rounded to four
fractional digits. Downgrade converts those values back to double precision
and therefore cannot restore binary precision discarded by the upgrade.
"""
from alembic import op
import sqlalchemy as sa


revision = "20261203_0003"
down_revision = "20261203_0002"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column(
            "transactions",
            "amount",
            existing_type=sa.Float(),
            type_=sa.Numeric(18, 4),
            postgresql_using="round(amount::numeric, 4)",
        )
    else:
        with op.batch_alter_table("transactions") as batch_op:
            batch_op.alter_column(
                "amount",
                existing_type=sa.Float(),
                type_=sa.Numeric(18, 4),
            )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column(
            "transactions",
            "amount",
            existing_type=sa.Numeric(18, 4),
            type_=sa.Float(),
            postgresql_using="amount::double precision",
        )
    else:
        with op.batch_alter_table("transactions") as batch_op:
            batch_op.alter_column(
                "amount",
                existing_type=sa.Numeric(18, 4),
                type_=sa.Float(),
            )
