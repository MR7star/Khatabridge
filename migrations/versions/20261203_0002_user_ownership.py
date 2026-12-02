"""Add user identities and nullable business ownership.

Revision ID: 20261203_0002
Revises: 20261203_0001
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa


revision = "20261203_0002"
down_revision = "20261203_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("login_identifier", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "login_identifier", name="uq_users_login_identifier"
        ),
    )
    op.create_index("ix_users_id", "users", ["id"], unique=False)
    with op.batch_alter_table("businesses") as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_businesses_owner_id_users", "users", ["owner_id"], ["id"]
        )
    op.create_index("ix_businesses_owner_id", "businesses", ["owner_id"])


def downgrade():
    op.drop_index("ix_businesses_owner_id", table_name="businesses")
    with op.batch_alter_table("businesses") as batch_op:
        batch_op.drop_constraint("fk_businesses_owner_id_users", type_="foreignkey")
        batch_op.drop_column("owner_id")
    op.drop_index("ix_users_id", table_name="users")
    op.drop_table("users")
