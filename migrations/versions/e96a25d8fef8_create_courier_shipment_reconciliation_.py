"""create courier shipment reconciliation and return tables

Revision ID: e96a25d8fef8
Revises: 
Create Date: 2026-11-28 14:21:53.217158

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e96a25d8fef8'
down_revision = '0001_create_core_schema'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "couriers" not in existing:
        op.create_table(
            "couriers",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("contact_name", sa.String(length=120), nullable=True),
            sa.Column("phone", sa.String(length=32), nullable=True),
            sa.Column("email", sa.String(length=255), nullable=True),
            sa.Column("address", sa.String(length=255), nullable=True),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("default_delivery_fee", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("default_return_fee", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("commission_percent", sa.Numeric(precision=5, scale=2), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("business_id", "name", name="uq_courier_business_name"),
        )
        op.create_index("ix_couriers_business_id", "couriers", ["business_id"])

    if "courier_tariffs" not in existing:
        op.create_table(
            "courier_tariffs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("courier_id", sa.Integer(), nullable=False),
            sa.Column("city", sa.String(length=80), nullable=False),
            sa.Column("delivery_fee", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("return_fee", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.ForeignKeyConstraint(["courier_id"], ["couriers.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("business_id", "courier_id", "city", name="uq_courier_tariff"),
        )
        op.create_index("ix_courier_tariffs_business_id", "courier_tariffs", ["business_id"])
        op.create_index("ix_courier_tariffs_courier_id", "courier_tariffs", ["courier_id"])

    if "shipments" not in existing:
        op.create_table(
            "shipments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("courier_id", sa.Integer(), nullable=False),
            sa.Column("tracking_number", sa.String(length=120), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("shipped_at", sa.DateTime(), nullable=True),
            sa.Column("delivered_at", sa.DateTime(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.ForeignKeyConstraint(["courier_id"], ["couriers.id"]),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("business_id", "order_id", name="uq_shipment_business_order"),
            sa.UniqueConstraint("business_id", "courier_id", "tracking_number", name="uq_shipment_courier_tracking"),
        )
        op.create_index("ix_shipments_business_id", "shipments", ["business_id"])
        op.create_index("ix_shipments_order_id", "shipments", ["order_id"])
        op.create_index("ix_shipments_courier_id", "shipments", ["courier_id"])

    if "shipment_history" not in existing:
        op.create_table(
            "shipment_history",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("shipment_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("note", sa.String(length=255), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_shipment_history_shipment_id", "shipment_history", ["shipment_id"])

    if "courier_settlements" not in existing:
        op.create_table(
            "courier_settlements",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("courier_id", sa.Integer(), nullable=False),
            sa.Column("settlement_number", sa.String(length=64), nullable=False),
            sa.Column("settlement_date", sa.Date(), nullable=False),
            sa.Column("expected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("collected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("transferred_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("commission_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("shipping_deductions", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("other_deductions", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("discrepancy_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.ForeignKeyConstraint(["courier_id"], ["couriers.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("business_id", "settlement_number", name="uq_settlement_business_number"),
        )
        op.create_index("ix_courier_settlements_business_id", "courier_settlements", ["business_id"])
        op.create_index("ix_courier_settlements_courier_id", "courier_settlements", ["courier_id"])

    if "settlement_items" not in existing:
        op.create_table(
            "settlement_items",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("settlement_id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("expected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("collected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("transferred_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
            sa.ForeignKeyConstraint(["settlement_id"], ["courier_settlements.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("settlement_id", "order_id", name="uq_settlement_order"),
        )
        op.create_index("ix_settlement_items_settlement_id", "settlement_items", ["settlement_id"])
        op.create_index("ix_settlement_items_order_id", "settlement_items", ["order_id"])

    if "return_records" not in existing:
        op.create_table(
            "return_records",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("business_id", sa.Integer(), nullable=False),
            sa.Column("shipment_id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("reason", sa.String(length=255), nullable=False),
            sa.Column("shipping_expense", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("product_condition", sa.String(length=32), nullable=False),
            sa.Column("refund_status", sa.String(length=32), nullable=False),
            sa.Column("restock_status", sa.String(length=32), nullable=False),
            sa.Column("physically_received", sa.Boolean(), nullable=False),
            sa.Column("restock_approved", sa.Boolean(), nullable=False),
            sa.Column("received_at", sa.DateTime(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
            sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_return_records_business_id", "return_records", ["business_id"])
        op.create_index("ix_return_records_shipment_id", "return_records", ["shipment_id"])
        op.create_index("ix_return_records_order_id", "return_records", ["order_id"])


def downgrade():
    for table in ("return_records", "settlement_items", "courier_settlements", "shipment_history", "shipments", "courier_tariffs", "couriers"):
        bind = op.get_bind()
        if table in set(sa.inspect(bind).get_table_names()):
            op.drop_table(table)
