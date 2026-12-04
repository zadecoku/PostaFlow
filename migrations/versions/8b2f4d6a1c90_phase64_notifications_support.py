"""phase 6.4 notifications, email outbox, support tickets and onboarding

Revision ID: 8b2f4d6a1c90
Revises: 1c4e7a9d3b52
Create Date: 2026-12-04

Additive only: creates new tables and adds nullable columns to
business_settings. No existing rows are modified.
"""
from alembic import op
import sqlalchemy as sa


revision = "8b2f4d6a1c90"
down_revision = "1c4e7a9d3b52"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("business_settings") as batch_op:
        batch_op.add_column(sa.Column("onboarding_dismissed_at", sa.DateTime()))
        batch_op.add_column(sa.Column("notifications_scanned_at", sa.DateTime()))

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="info"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("link_path", sa.String(length=255)),
        sa.Column("required_permission", sa.String(length=64)),
        sa.Column("dedupe_key", sa.String(length=160), nullable=False),
        sa.Column("read_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "user_id", "dedupe_key", name="uq_notifications_recipient_dedupe"),
    )
    op.create_index("ix_notifications_business_id", "notifications", ["business_id"])
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_category", "notifications", ["category"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
    op.create_index(
        "ix_notifications_recipient_unread", "notifications", ["business_id", "user_id", "read_at"]
    )

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "user_id", "category", name="uq_notification_pref"),
    )
    op.create_index("ix_notification_preferences_business_id", "notification_preferences", ["business_id"])
    op.create_index("ix_notification_preferences_user_id", "notification_preferences", ["user_id"])

    op.create_table(
        "email_outbox",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer()),
        sa.Column("user_id", sa.Integer()),
        sa.Column("notification_id", sa.Integer()),
        sa.Column("to_email", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("text_body", sa.Text(), nullable=False),
        sa.Column("html_body", sa.Text()),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="preview"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["notification_id"], ["notifications.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_email_outbox_business_id", "email_outbox", ["business_id"])
    op.create_index("ix_email_outbox_user_id", "email_outbox", ["user_id"])
    op.create_index("ix_email_outbox_notification_id", "email_outbox", ["notification_id"])
    op.create_index("ix_email_outbox_status_created", "email_outbox", ["status", "created_at"])

    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("assigned_admin_id", sa.Integer()),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="other"),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("last_activity_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("closed_at", sa.DateTime()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["assigned_admin_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_tickets_business_id", "support_tickets", ["business_id"])
    op.create_index("ix_support_tickets_created_by_id", "support_tickets", ["created_by_id"])
    op.create_index("ix_support_tickets_assigned_admin_id", "support_tickets", ["assigned_admin_id"])
    op.create_index("ix_support_tickets_business_status", "support_tickets", ["business_id", "status"])
    op.create_index("ix_support_tickets_status_activity", "support_tickets", ["status", "last_activity_at"])

    op.create_table(
        "support_ticket_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ticket_id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("is_platform_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_internal", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["ticket_id"], ["support_tickets.id"]),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"]),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_ticket_messages_ticket_id", "support_ticket_messages", ["ticket_id"])
    op.create_index("ix_support_ticket_messages_business_id", "support_ticket_messages", ["business_id"])
    op.create_index("ix_support_ticket_messages_author_id", "support_ticket_messages", ["author_id"])
    op.create_index("ix_support_ticket_messages_created_at", "support_ticket_messages", ["created_at"])


def downgrade():
    for index in (
        "ix_support_ticket_messages_created_at", "ix_support_ticket_messages_author_id",
        "ix_support_ticket_messages_business_id", "ix_support_ticket_messages_ticket_id",
    ):
        op.drop_index(index, table_name="support_ticket_messages")
    op.drop_table("support_ticket_messages")
    for index in (
        "ix_support_tickets_status_activity", "ix_support_tickets_business_status",
        "ix_support_tickets_assigned_admin_id", "ix_support_tickets_created_by_id",
        "ix_support_tickets_business_id",
    ):
        op.drop_index(index, table_name="support_tickets")
    op.drop_table("support_tickets")
    for index in (
        "ix_email_outbox_status_created", "ix_email_outbox_notification_id",
        "ix_email_outbox_user_id", "ix_email_outbox_business_id",
    ):
        op.drop_index(index, table_name="email_outbox")
    op.drop_table("email_outbox")
    op.drop_index("ix_notification_preferences_user_id", table_name="notification_preferences")
    op.drop_index("ix_notification_preferences_business_id", table_name="notification_preferences")
    op.drop_table("notification_preferences")
    for index in (
        "ix_notifications_recipient_unread", "ix_notifications_created_at",
        "ix_notifications_category", "ix_notifications_user_id", "ix_notifications_business_id",
    ):
        op.drop_index(index, table_name="notifications")
    op.drop_table("notifications")
    with op.batch_alter_table("business_settings") as batch_op:
        batch_op.drop_column("notifications_scanned_at")
        batch_op.drop_column("onboarding_dismissed_at")
