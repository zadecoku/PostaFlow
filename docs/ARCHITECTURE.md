# Architecture

PostaFlow uses a Flask application factory, SQLAlchemy models, Flask-Login, CSRF protection, Flask-Migrate, and Blueprint-based feature modules.

## Tenant isolation
Every tenant-owned record includes `business_id`. Routes call `current_business()` and retrieve objects only after confirming the object belongs to the current business. Customer and product search is scoped before SQL execution.

## Money
Monetary values use SQLAlchemy `Numeric(12, 2)` and Python `Decimal`. Historical order item prices and costs are snapshots.

## Inventory
Order creation and status transitions use a transaction; stock is prevented from becoming negative. Available stock is physical minus reserved. Registering a return does not restock automatically: stock is restored only after the item is physically received and restocking is approved for a resalable condition, and each returned item is restocked at most once.

## Notifications (Phase 6.4)
`app/notification_service.py` generates per-recipient in-app notifications (low stock, delayed orders/shipments, outstanding COD, trial/period expiry, support replies). Duplicates are prevented by the unique constraint `(business_id, user_id, dedupe_key)`, where the key encodes one alert "episode". Recipients must be active members holding the category permission; the permission is re-checked when notifications are read. Generation runs via `flask generate-notifications` and via a throttled (15 min) scan on dashboard/notification-center loads. Notification emails are recorded in `email_outbox` and are only transmitted when `NOTIFICATION_EMAILS_ENABLED=true` and SMTP is configured.

## Help, support, onboarding, legal (Phase 6.4)
- Help content is versioned in `app/help/content.py` (no database), rendered with autoescaping; search is diacritic-insensitive.
- Support tickets (`support_tickets`, `support_ticket_messages`) are tenant-scoped; platform-admin actions are written to `platform_audit_logs`; internal notes are never shown to tenants.
- The onboarding checklist is computed from existing records (`app/onboarding_service.py`); only the dismissal timestamp is stored.
- Legal pages are public drafts; open items are listed in `docs/LEGAL_ASSUMPTIONS.md`.
