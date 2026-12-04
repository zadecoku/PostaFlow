"""separate platform admin identity from tenant memberships

Revision ID: b71c4a9d2e10
Revises: c8a4d2f6b1e3
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "b71c4a9d2e10"
down_revision = "c8a4d2f6b1e3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("platform_admin", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "business_memberships",
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    )


def downgrade():
    with op.batch_alter_table("business_memberships") as batch_op:
        batch_op.drop_column("active")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("platform_admin")
