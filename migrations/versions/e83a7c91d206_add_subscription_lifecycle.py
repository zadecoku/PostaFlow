"""add subscription plans, trial lifecycle, and manual payment records

Revision ID: e83a7c91d206
Revises: d4e6f82a9c31
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "e83a7c91d206"
down_revision = "d4e6f82a9c31"
branch_labels = None
depends_on = None


PLANS = (
    (
        "trial", "Provë 14-ditore", "0.00",
        '["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
        '{"users":5,"orders_month":100,"active_products":100}',
    ),
    (
        "starter", "Starter", "990.00",
        '["core","shipping","returns","reconciliation","expenses"]',
        '{"users":1,"orders_month":50,"active_products":50}',
    ),
    (
        "professional", "Professional", "1990.00",
        '["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
        '{"users":5,"orders_month":500,"active_products":500}',
    ),
    (
        "business", "Business", "3490.00",
        '["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
        '{"users":null,"orders_month":null,"active_products":null}',
    ),
    (
        "legacy", "Legacy", "0.00",
        '["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
        "{}",
    ),
)


def upgrade():
    op.create_table(
        "subscription_plans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("monthly_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("features_json", sa.Text(), nullable=False),
        sa.Column("usage_limits_json", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )
    op.create_table(
        "business_subscriptions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("trial_started_at", sa.DateTime()),
        sa.Column("trial_ends_at", sa.DateTime()),
        sa.Column("current_period_start", sa.DateTime()),
        sa.Column("current_period_end", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id"),
    )
    op.create_index("ix_business_subscriptions_business_id", "business_subscriptions", ["business_id"])
    op.create_index("ix_business_subscriptions_status", "business_subscriptions", ["status"])
    op.create_table(
        "subscription_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reference", sa.String(length=120)),
        sa.Column("note", sa.String(length=500)),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("confirmed_by", sa.Integer()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["subscription_id"], ["business_subscriptions.id"]),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["confirmed_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "reference", name="uq_subscription_payment_reference"),
    )
    op.create_index("ix_subscription_payments_business_id", "subscription_payments", ["business_id"])
    op.create_index("ix_subscription_payments_subscription_id", "subscription_payments", ["subscription_id"])
    op.create_index("ix_subscription_payments_status", "subscription_payments", ["status"])
    op.create_table(
        "subscription_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer()),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("details", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["subscription_id"], ["business_subscriptions.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscription_history_business_id", "subscription_history", ["business_id"])
    op.create_index("ix_subscription_history_subscription_id", "subscription_history", ["subscription_id"])

    bind = op.get_bind()
    for key, name, price, features_json, limits_json in PLANS:
        bind.execute(
            sa.text(
                "INSERT INTO subscription_plans "
                "(key, name, monthly_price, currency, features_json, usage_limits_json, active, created_at) "
                "VALUES (:key, :name, :price, 'ALL', :features, :limits, :active, CURRENT_TIMESTAMP)"
            ),
            {
                "key": key,
                "name": name,
                "price": price,
                "features": features_json,
                "limits": limits_json,
                "active": key in {"starter", "professional", "business"},
            },
        )
    bind.execute(
        sa.text(
            "INSERT INTO business_subscriptions "
            "(business_id, plan_id, status, created_at, updated_at) "
            "SELECT businesses.id, subscription_plans.id, 'grandfathered', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
            "FROM businesses CROSS JOIN subscription_plans "
            "WHERE subscription_plans.key = 'legacy'"
        )
    )


def downgrade():
    op.drop_index("ix_subscription_history_subscription_id", table_name="subscription_history")
    op.drop_index("ix_subscription_history_business_id", table_name="subscription_history")
    op.drop_table("subscription_history")
    op.drop_index("ix_subscription_payments_status", table_name="subscription_payments")
    op.drop_index("ix_subscription_payments_subscription_id", table_name="subscription_payments")
    op.drop_index("ix_subscription_payments_business_id", table_name="subscription_payments")
    op.drop_table("subscription_payments")
    op.drop_index("ix_business_subscriptions_status", table_name="business_subscriptions")
    op.drop_index("ix_business_subscriptions_business_id", table_name="business_subscriptions")
    op.drop_table("business_subscriptions")
    op.drop_table("subscription_plans")
