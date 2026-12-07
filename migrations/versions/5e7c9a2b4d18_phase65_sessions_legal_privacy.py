"""phase 6.5 session versioning, legal acceptances and privacy data requests

Revision ID: 5e7c9a2b4d18
Revises: 8b2f4d6a1c90
Create Date: 2026-12-07

Additive only: adds users.session_version (NOT NULL, server default 0) and
creates legal_acceptances and data_requests. No existing rows are modified
and existing users are not recorded as having accepted any document.
"""
from alembic import op
import sqlalchemy as sa


revision = "5e7c9a2b4d18"
down_revision = "8b2f4d6a1c90"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "legal_acceptances",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("document", sa.String(length=32), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=False),
        sa.Column("ip_hash", sa.String(length=64)),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "document", "version", name="uq_legal_acceptance_version"),
    )
    op.create_index("ix_legal_acceptances_user_id", "legal_acceptances", ["user_id"])

    op.create_table(
        "data_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer()),
        sa.Column("request_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="submitted"),
        sa.Column("details", sa.String(length=2000), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("handled_by_id", sa.Integer()),
        sa.Column("handled_at", sa.DateTime()),
        sa.Column("resolution_note", sa.String(length=2000)),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["handled_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_data_requests_user_id", "data_requests", ["user_id"])
    op.create_index("ix_data_requests_business_id", "data_requests", ["business_id"])
    op.create_index("ix_data_requests_status", "data_requests", ["status"])
    op.create_index("ix_data_requests_created_at", "data_requests", ["created_at"])


def downgrade():
    for index in (
        "ix_data_requests_created_at", "ix_data_requests_status",
        "ix_data_requests_business_id", "ix_data_requests_user_id",
    ):
        op.drop_index(index, table_name="data_requests")
    op.drop_table("data_requests")
    op.drop_index("ix_legal_acceptances_user_id", table_name="legal_acceptances")
    op.drop_table("legal_acceptances")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("session_version")
