"""phase 6.3 advanced order management

Revision ID: 1c4e7a9d3b52
Revises: 7a3d1c9e6b42
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa


revision = "1c4e7a9d3b52"
down_revision = "7a3d1c9e6b42"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("orders") as batch_op:
        batch_op.add_column(sa.Column("customer_notes", sa.Text()))
        batch_op.add_column(sa.Column("delivery_address", sa.String(length=255)))
        batch_op.add_column(sa.Column("contact_phone", sa.String(length=32)))
        batch_op.add_column(sa.Column("contact_email", sa.String(length=255)))
        batch_op.add_column(sa.Column("payment_method", sa.String(length=32), nullable=False, server_default="not_specified"))
        batch_op.add_column(sa.Column("responsible_user_id", sa.Integer()))
        batch_op.add_column(sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("0")))
        batch_op.add_column(sa.Column("edit_version", sa.Integer(), nullable=False, server_default="1"))
        batch_op.create_foreign_key("fk_orders_responsible_user", "users", ["responsible_user_id"], ["id"])
        batch_op.create_index("ix_orders_responsible_user_id", ["responsible_user_id"])
        batch_op.create_index("ix_orders_archived", ["archived"])
        batch_op.create_index("ix_orders_created_at", ["created_at"])
        batch_op.create_index("ix_orders_status", ["status"])
        batch_op.create_index("ix_orders_payment_status", ["payment_status"])

    with op.batch_alter_table("order_items") as batch_op:
        batch_op.add_column(sa.Column("product_name_snapshot", sa.String(length=160)))
        batch_op.add_column(sa.Column("variant_attributes_snapshot", sa.Text()))
        batch_op.add_column(sa.Column("sku_snapshot", sa.String(length=64)))
        batch_op.add_column(sa.Column("discount_snapshot", sa.Numeric(12, 2), nullable=False, server_default="0"))

    op.create_table(
        "order_activity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("previous_value", sa.Text()),
        sa.Column("new_value", sa.Text()),
        sa.Column("user_id", sa.Integer()),
        sa.Column("reason", sa.String(length=255)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_activity_business_id", "order_activity", ["business_id"])
    op.create_index("ix_order_activity_order_id", "order_activity", ["order_id"])
    op.create_index("ix_order_activity_event_type", "order_activity", ["event_type"])
    op.create_index("ix_order_activity_user_id", "order_activity", ["user_id"])
    op.create_index("ix_order_activity_created_at", "order_activity", ["created_at"])

    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE orders SET delivery_address = "
        "(SELECT address FROM customers WHERE customers.id = orders.customer_id), "
        "contact_phone = (SELECT phone FROM customers WHERE customers.id = orders.customer_id)"
    ))
    bind.execute(sa.text(
        "UPDATE order_items SET product_name_snapshot = "
        "(SELECT name FROM products WHERE products.id = order_items.product_id), "
        "sku_snapshot = (SELECT sku FROM products WHERE products.id = order_items.product_id)"
    ))


def downgrade():
    op.drop_index("ix_order_activity_created_at", table_name="order_activity")
    op.drop_index("ix_order_activity_user_id", table_name="order_activity")
    op.drop_index("ix_order_activity_event_type", table_name="order_activity")
    op.drop_index("ix_order_activity_order_id", table_name="order_activity")
    op.drop_index("ix_order_activity_business_id", table_name="order_activity")
    op.drop_table("order_activity")
    with op.batch_alter_table("order_items") as batch_op:
        batch_op.drop_column("discount_snapshot")
        batch_op.drop_column("sku_snapshot")
        batch_op.drop_column("variant_attributes_snapshot")
        batch_op.drop_column("product_name_snapshot")
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_index("ix_orders_payment_status")
        batch_op.drop_index("ix_orders_status")
        batch_op.drop_index("ix_orders_created_at")
        batch_op.drop_index("ix_orders_archived")
        batch_op.drop_index("ix_orders_responsible_user_id")
        batch_op.drop_constraint("fk_orders_responsible_user", type_="foreignkey")
        batch_op.drop_column("edit_version")
        batch_op.drop_column("archived")
        batch_op.drop_column("responsible_user_id")
        batch_op.drop_column("payment_method")
        batch_op.drop_column("contact_email")
        batch_op.drop_column("contact_phone")
        batch_op.drop_column("delivery_address")
        batch_op.drop_column("customer_notes")
