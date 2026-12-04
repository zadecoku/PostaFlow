"""add finance expense audit and return item tables

Revision ID: c8a4d2f6b1e3
Revises: e96a25d8fef8
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = 'c8a4d2f6b1e3'
down_revision = 'e96a25d8fef8'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    if "expenses" not in existing:
        op.create_table(
            "expenses",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False),
            sa.Column("expense_date", sa.Date(), nullable=False),
            sa.Column("payment_method", sa.String(length=64), nullable=False),
            sa.Column("supplier", sa.String(length=160), nullable=True),
            sa.Column("reference", sa.String(length=128), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("document_path", sa.String(length=255), nullable=True),
            sa.Column("original_name", sa.String(length=255), nullable=True),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_expenses_business_id", "expenses", ["business_id"])
    if "financial_audit_logs" not in existing:
        op.create_table(
            "financial_audit_logs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("entity_type", sa.String(length=64), nullable=False),
            sa.Column("entity_id", sa.Integer(), nullable=False),
            sa.Column("action", sa.String(length=32), nullable=False),
            sa.Column("details", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_financial_audit_logs_business_id", "financial_audit_logs", ["business_id"])
    if "return_items" not in existing:
        op.create_table(
            "return_items",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("return_record_id", sa.Integer(), nullable=False),
            sa.Column("order_item_id", sa.Integer(), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("refund_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("restocked_quantity", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["return_record_id"], ["return_records.id"]),
            sa.ForeignKeyConstraint(["order_item_id"], ["order_items.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("return_record_id", "order_item_id", name="uq_return_record_order_item"),
        )
        op.create_index("ix_return_items_return_record_id", "return_items", ["return_record_id"])
        op.create_index("ix_return_items_order_item_id", "return_items", ["order_item_id"])


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in ("return_items", "financial_audit_logs", "expenses"):
        if table in existing:
            op.drop_table(table)
