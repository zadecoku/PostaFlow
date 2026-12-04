"""add platform administrator audit log

Revision ID: a61c9f3d7e24
Revises: c9a41e7d2f60
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "a61c9f3d7e24"
down_revision = "c9a41e7d2f60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "platform_audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("object_type", sa.String(length=40), nullable=False),
        sa.Column("object_id", sa.String(length=64), nullable=False),
        sa.Column("details", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_platform_audit_logs_actor_user_id",
        "platform_audit_logs",
        ["actor_user_id"],
    )
    op.create_index(
        "ix_platform_audit_logs_action",
        "platform_audit_logs",
        ["action"],
    )
    op.create_index(
        "ix_platform_audit_logs_created_at",
        "platform_audit_logs",
        ["created_at"],
    )


def downgrade():
    op.drop_index("ix_platform_audit_logs_created_at", table_name="platform_audit_logs")
    op.drop_index("ix_platform_audit_logs_action", table_name="platform_audit_logs")
    op.drop_index("ix_platform_audit_logs_actor_user_id", table_name="platform_audit_logs")
    op.drop_table("platform_audit_logs")
