"""phase 6.2 customer catalog and inventory structures

Revision ID: 7a3d1c9e6b42
Revises: 5f7c2a9e4b11
Create Date: 2026-12-03
"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "7a3d1c9e6b42"
down_revision = "5f7c2a9e4b11"
branch_labels = None
depends_on = None


def upgrade():
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    with op.batch_alter_table("customers") as batch_op:
        batch_op.add_column(sa.Column("alternate_phone", sa.String(length=32)))
        batch_op.add_column(sa.Column("phone_normalized", sa.String(length=32)))
        batch_op.add_column(sa.Column("email", sa.String(length=255)))
        batch_op.add_column(sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")))
        batch_op.add_column(sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")))
    op.create_index("ix_customers_phone_normalized", "customers", ["phone_normalized"])
    op.create_index("ix_customers_email", "customers", ["email"])

    op.create_table(
        "product_categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "name", name="uq_category_business_name"),
    )
    op.create_index("ix_product_categories_business_id", "product_categories", ["business_id"])

    op.create_table(
        "suppliers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("company_name", sa.String(length=160)),
        sa.Column("contact_person", sa.String(length=120)),
        sa.Column("phone", sa.String(length=32)),
        sa.Column("email", sa.String(length=255)),
        sa.Column("country", sa.String(length=80)),
        sa.Column("city", sa.String(length=80)),
        sa.Column("address", sa.String(length=255)),
        sa.Column("notes", sa.Text()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "name", name="uq_supplier_business_name"),
    )
    op.create_index("ix_suppliers_business_id", "suppliers", ["business_id"])

    with op.batch_alter_table("products") as batch_op:
        batch_op.add_column(sa.Column("barcode", sa.String(length=64)))
        batch_op.add_column(sa.Column("description", sa.Text()))
        batch_op.add_column(sa.Column("category_id", sa.Integer()))
        batch_op.add_column(sa.Column("supplier_id", sa.Integer()))
        batch_op.add_column(sa.Column("image_path", sa.String(length=255)))
        batch_op.add_column(sa.Column("reserved_quantity", sa.Integer(), nullable=False, server_default=sa.text("0")))
        batch_op.create_foreign_key("fk_products_category", "product_categories", ["category_id"], ["id"])
        batch_op.create_foreign_key("fk_products_supplier", "suppliers", ["supplier_id"], ["id"])
    op.create_index("ix_products_barcode", "products", ["barcode"])
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_index("ix_products_supplier_id", "products", ["supplier_id"])

    op.create_table(
        "product_variants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("sku", sa.String(length=64)),
        sa.Column("barcode", sa.String(length=64)),
        sa.Column("attributes_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("purchase_cost", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("selling_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("physical_stock", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reserved_stock", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("minimum_stock", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "sku", name="uq_variant_business_sku"),
        sa.UniqueConstraint("product_id", "attributes_json", name="uq_variant_product_attributes"),
    )
    op.create_index("ix_product_variants_business_id", "product_variants", ["business_id"])
    op.create_index("ix_product_variants_product_id", "product_variants", ["product_id"])
    op.create_index("ix_product_variants_sku", "product_variants", ["sku"])
    op.create_index("ix_product_variants_barcode", "product_variants", ["barcode"])

    with op.batch_alter_table("order_items") as batch_op:
        batch_op.add_column(sa.Column("variant_id", sa.Integer()))
        batch_op.create_foreign_key("fk_order_items_variant", "product_variants", ["variant_id"], ["id"])

    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.add_column(sa.Column("variant_id", sa.Integer()))
        batch_op.add_column(sa.Column("movement_type", sa.String(length=40), nullable=False, server_default="manual_adjustment"))
        batch_op.add_column(sa.Column("quantity", sa.Integer()))
        batch_op.add_column(sa.Column("previous_physical", sa.Integer()))
        batch_op.add_column(sa.Column("new_physical", sa.Integer()))
        batch_op.add_column(sa.Column("previous_reserved", sa.Integer()))
        batch_op.add_column(sa.Column("new_reserved", sa.Integer()))
        batch_op.add_column(sa.Column("reference_type", sa.String(length=40)))
        batch_op.add_column(sa.Column("reference_id", sa.String(length=64)))
        batch_op.add_column(sa.Column("user_id", sa.Integer()))
        batch_op.create_foreign_key("fk_inventory_variant", "product_variants", ["variant_id"], ["id"])
        batch_op.create_foreign_key("fk_inventory_user", "users", ["user_id"], ["id"])

    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE customers SET phone_normalized = lower("
        "replace(replace(replace(replace(replace(phone, ' ', ''), '-', ''), '/', ''), '.', ''), '+', '')"
        ")"
    ))
    for row in bind.execute(sa.text(
        "SELECT id, business_id, stock_quantity, reserved_quantity FROM products"
    )).mappings():
        bind.execute(sa.text(
            "INSERT INTO inventory_movements "
            "(business_id, product_id, quantity_change, reason, variant_id, movement_type, quantity, "
            "previous_physical, new_physical, previous_reserved, new_reserved, reference_type, reference_id, user_id, created_at) "
            "VALUES (:business_id, :product_id, 0, 'opening_balance', NULL, 'opening_balance', :physical, "
            "0, :physical, 0, :reserved, NULL, NULL, NULL, :created_at)"
        ), {
            "business_id": row["business_id"],
            "product_id": row["id"],
            "physical": row["stock_quantity"],
            "reserved": row["reserved_quantity"],
            "created_at": now,
        })


def downgrade():
    op.drop_table("product_variants")
    with op.batch_alter_table("inventory_movements") as batch_op:
        for column in (
            "variant_id", "movement_type", "quantity", "previous_physical", "new_physical",
            "previous_reserved", "new_reserved", "reference_type", "reference_id", "user_id",
        ):
            batch_op.drop_column(column)
    with op.batch_alter_table("order_items") as batch_op:
        batch_op.drop_column("variant_id")
    op.drop_index("ix_products_supplier_id", table_name="products")
    op.drop_index("ix_products_category_id", table_name="products")
    op.drop_index("ix_products_barcode", table_name="products")
    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_constraint("fk_products_supplier", type_="foreignkey")
        batch_op.drop_constraint("fk_products_category", type_="foreignkey")
        for column in ("barcode", "description", "category_id", "supplier_id", "image_path", "reserved_quantity"):
            batch_op.drop_column(column)
    op.drop_index("ix_suppliers_business_id", table_name="suppliers")
    op.drop_table("suppliers")
    op.drop_index("ix_product_categories_business_id", table_name="product_categories")
    op.drop_table("product_categories")
    op.drop_index("ix_customers_email", table_name="customers")
    op.drop_index("ix_customers_phone_normalized", table_name="customers")
    with op.batch_alter_table("customers") as batch_op:
        for column in ("alternate_phone", "phone_normalized", "email", "active", "created_at"):
            batch_op.drop_column(column)
