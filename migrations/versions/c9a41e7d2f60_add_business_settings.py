"""add tenant business settings

Revision ID: c9a41e7d2f60
Revises: f23b8a7d416c
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "c9a41e7d2f60"
down_revision = "f23b8a7d416c"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "business_settings",
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("address", sa.String(length=255)),
        sa.Column("contact_email", sa.String(length=255)),
        sa.Column("logo_path", sa.String(length=255)),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="Europe/Tirane"),
        sa.Column("default_courier_id", sa.Integer()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["default_courier_id"], ["couriers.id"]),
        sa.PrimaryKeyConstraint("business_id"),
    )
    op.get_bind().execute(
        sa.text(
            "INSERT INTO business_settings (business_id, timezone) "
            "SELECT id, 'Europe/Tirane' FROM businesses"
        )
    )


def downgrade():
    op.drop_table("business_settings")
