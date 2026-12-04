"""add granular permissions and persistent login throttling

Revision ID: d4e6f82a9c31
Revises: b71c4a9d2e10
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "d4e6f82a9c31"
down_revision = "b71c4a9d2e10"
branch_labels = None
depends_on = None


PERMISSIONS = (
    ("view_dashboard", "Shikon panelin"),
    ("view_orders", "Shikon porositë"),
    ("create_orders", "Krijon porosi"),
    ("edit_orders", "Përditëson porosi"),
    ("view_customers", "Shikon klientët"),
    ("manage_customers", "Menaxhon klientët"),
    ("view_products", "Shikon produktet"),
    ("manage_products", "Menaxhon produktet"),
    ("manage_inventory", "Menaxhon stokun"),
    ("view_shipments", "Shikon dërgesat"),
    ("manage_shipments", "Menaxhon dërgesat"),
    ("view_couriers", "Shikon korrierët"),
    ("manage_couriers", "Menaxhon korrierët"),
    ("view_settlements", "Shikon rakordimet"),
    ("manage_settlements", "Menaxhon rakordimet"),
    ("view_returns", "Shikon kthimet"),
    ("manage_returns", "Menaxhon kthimet"),
    ("view_expenses", "Shikon shpenzimet"),
    ("manage_expenses", "Menaxhon shpenzimet"),
    ("view_financial_reports", "Shikon raportet financiare"),
    ("view_sales_reports", "Shikon raportet e shitjeve"),
    ("export_business_data", "Eksporton të dhënat e biznesit"),
    ("manage_team", "Menaxhon ekipin"),
    ("manage_subscription", "Menaxhon abonimin"),
    ("manage_settings", "Menaxhon cilësimet"),
)

ROLE_PERMISSIONS = {
    "owner": {key for key, _ in PERMISSIONS},
    "manager": {key for key, _ in PERMISSIONS} - {
        "manage_team", "manage_subscription", "manage_settings",
    },
    "employee": {
        "view_dashboard", "view_orders", "create_orders", "edit_orders",
        "view_customers", "manage_customers",
    },
    "sales": {
        "view_dashboard", "view_orders", "create_orders", "edit_orders",
        "view_customers", "manage_customers",
    },
    "warehouse": {
        "view_dashboard", "view_products", "manage_products", "manage_inventory",
        "view_shipments", "manage_shipments",
    },
    "finance": {
        "view_dashboard", "view_settlements", "manage_settlements", "view_expenses",
        "manage_expenses", "view_financial_reports", "view_sales_reports",
        "export_business_data",
    },
}


def upgrade():
    op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=160), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )
    op.create_table(
        "role_permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("permission_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"]),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
    )
    op.create_index("ix_role_permissions_role_id", "role_permissions", ["role_id"])
    op.create_index("ix_role_permissions_permission_id", "role_permissions", ["permission_id"])
    op.create_table(
        "membership_permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("membership_id", sa.Integer(), nullable=False),
        sa.Column("permission_id", sa.Integer(), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["membership_id"], ["business_memberships.id"]),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("membership_id", "permission_id", name="uq_membership_permission"),
    )
    op.create_index(
        "ix_membership_permissions_membership_id",
        "membership_permissions",
        ["membership_id"],
    )
    op.create_index(
        "ix_membership_permissions_permission_id",
        "membership_permissions",
        ["permission_id"],
    )
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bucket_key", sa.String(length=64), nullable=False),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_login_attempts_bucket_key", "login_attempts", ["bucket_key"])
    op.create_index("ix_login_attempts_attempted_at", "login_attempts", ["attempted_at"])

    bind = op.get_bind()
    bind.execute(
        sa.text("INSERT INTO permissions (key, description) VALUES (:key, :description)"),
        [{"key": key, "description": description} for key, description in PERMISSIONS],
    )
    existing_roles = {
        row.name: row.id for row in bind.execute(sa.text("SELECT id, name FROM roles"))
    }
    for role_name in ROLE_PERMISSIONS:
        if role_name not in existing_roles:
            bind.execute(sa.text("INSERT INTO roles (name) VALUES (:name)"), {"name": role_name})
            existing_roles[role_name] = bind.execute(
                sa.text("SELECT id FROM roles WHERE name = :name"), {"name": role_name}
            ).scalar_one()

    permission_ids = {
        row.key: row.id for row in bind.execute(sa.text("SELECT id, key FROM permissions"))
    }
    assignments = []
    for role_name, permission_keys in ROLE_PERMISSIONS.items():
        assignments.extend(
            {"role_id": existing_roles[role_name], "permission_id": permission_ids[key]}
            for key in sorted(permission_keys)
        )
    bind.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "VALUES (:role_id, :permission_id)"
        ),
        assignments,
    )


def downgrade():
    for index in ("ix_login_attempts_attempted_at", "ix_login_attempts_bucket_key"):
        op.drop_index(index, table_name="login_attempts")
    op.drop_table("login_attempts")
    for index in (
        "ix_membership_permissions_permission_id",
        "ix_membership_permissions_membership_id",
    ):
        op.drop_index(index, table_name="membership_permissions")
    op.drop_table("membership_permissions")
    for index in ("ix_role_permissions_permission_id", "ix_role_permissions_role_id"):
        op.drop_index(index, table_name="role_permissions")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
