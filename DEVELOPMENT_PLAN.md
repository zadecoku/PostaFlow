# PostaFlow development plan

## Completed
- Flask application factory and SQLite/PostgreSQL configuration
- Business, membership, and role models
- Tenant-scoped authentication and granular permission enforcement
- Dashboard, customer, product, and order modules
- Decimal-based order totals and historical item cost snapshots
- Basic inventory movement and negative-stock protection
- Public landing page and registration
- Responsive Albanian interface
- Seed data and pytest coverage
- Courier CRUD, tariffs, shipments, shipment history, manifests, COD settlement, and approved return/restocking workflows
- Expense records and uploads, centralized Decimal financial calculations, cash flow, profitability and protected exports
- Safe Alembic upgrade path, explicit active membership checks, authorized workspace switching, and platform-admin identity separated from tenant roles
- Login rate limiting, configurable tenant permissions, subscriptions and 14-day trials, manual payment records, team invitations and audit history
- Business profile, contact details, timezone/currency and default-courier settings, secure logo upload, and password changes
- Platform dashboard with business suspension/reactivation, trial extensions, plan feature/user-limit configuration, manual payment review, estimated MRR, and privileged-action audit history
- Responsive public landing page with database-driven plan prices/features, an FAQ, authentication-aware navigation, and optional configured contact email

## Phase 5 remaining
- Configure an actual public support address and mail provider before automated invitation delivery or password recovery.
- Decide and implement any plan limits beyond active/pending team-member counts.
- Perform external security review, production configuration and deployment hardening before release.
- Continue browser and regression verification for future modules; this status does not authorize public deployment.

## SaaS configuration
- Apply migrations with `python -m flask --app run.py db upgrade` before starting the application.
- Provision a platform administrator only in local development with `ALLOW_SUPER_ADMIN_PROVISIONING=true` and `flask --app run.py provision-platform-admin`.
- Set `PUBLIC_CONTACT_EMAIL` to show a contact link on the public landing page. It is intentionally omitted when not configured.
- Subscription plan prices are configured in the platform-admin interface. Manual payment confirmation is not a payment-provider integration. MRR is a current plan-price run-rate, not recognized or collected revenue.

## Acceptance criteria
- Every business record is queried by `business_id`
- Every mutation verifies authorization and tenant ownership
- Monetary fields use `Numeric`/`Decimal`
- Stock cannot become negative
- Core routes require login except public pages
- Platform-wide actions require a database-verified platform-admin identity and are recorded in the platform audit log
- No production payment, email, courier integration, deployment, or bank-balance claims without the corresponding verified service/data

## Phase 6.1 completed
- Central quota enforcement for monthly orders, active products, team seats, and plan features using database-configured plan limits.
- Subscription usage dashboard with period, remaining allowances, progress bars, 80/90/100% Albanian warnings, and renewal actions.
- Trial, paid-period, expired, suspended, downgrade, and manual-renewal behavior verified with existing data preserved.
- Secure email verification and forgot-password/reset workflows with hashed random tokens, expiry, single use, generic responses, and rate limiting.
- Central SMTP abstraction and development-only session email previews.
- Authentication UI includes forgot-password link, password visibility controls, confirmation fields, and Albanian validation.
- Additive migration `5f7c2a9e4b11` adds email-verification and password-reset token tables and marks existing users verified by policy.

## Phase 6.2 completed and remaining
- Customer profiles, analytics, search, pagination, duplicate detection, archive/restore, and protected exports.
- Product categories, suppliers, variants, detail pages, stock movement ledger, inventory dashboard, and Decimal valuation.
- Central inventory invariants and order reservation/fulfillment/cancellation integration.
- CSV/Excel product import preview/confirmation and export formula protection.
- Additive migration `7a3d1c9e6b42` preserves existing products, stock quantities, and order records.

## Phase 6.3 completed
- Additive migration `1c4e7a9d3b52` adds order contact/address/payment/responsible/archiving fields, immutable item snapshots, order indexes, and immutable order activity records.
- Order details, variant selection, transactional pre-fulfillment editing, duplicate-order references, normalized sources, status/activity history, archiving, advanced filtering, bulk archive/status operations, and printable/PDF summaries.
- Central reporting service for sales totals, source/city distributions, product/variant historical profitability, customer repeat purchases, courier success rates, outstanding COD, partial/damaged returns, inventory valuation/movement, and financial integration.
- Analytical CSV, XLSX, and PDF exports use selected business-timezone date ranges and formula-safe spreadsheet values.
- Latest complete pytest result: 71 passed.
- 390px browser verification was completed in Phase 6.4 (a document-overflow defect was found and fixed).

## Phase 6.4 completed
- Additive migration `8b2f4d6a1c90` adds `notifications`, `notification_preferences`, `email_outbox`, `support_tickets`, `support_ticket_messages`, and nullable `business_settings.onboarding_dismissed_at` / `notifications_scanned_at`. Applied to the local database after a verified backup (`instance/postaflow.pre-phase6.4-20261204.db`), a rehearsal on a copy, and a downgrade/re-upgrade test; all 37 pre-existing tables compared identical, `integrity_check` ok, no FK violations.
- Notification center, unread badge, mark read / mark all, preferences, permission-aware and tenant-scoped delivery, database-enforced duplicate prevention, `generate-notifications` CLI and throttled on-load scans.
- Email outbox with secure autoescaped templates, development-only preview page, explicit `NOTIFICATION_EMAILS_ENABLED` send gate (default off) and `purge-email-outbox` CLI.
- Help center with 14 Albanian articles, FAQ, diacritic-insensitive search and contextual help links.
- Support tickets for businesses and platform-admin management with audit logging and internal notes.
- Onboarding checklist computed from real records; dismissible and restorable by `manage_settings`.
- Draft legal pages with visible draft banner and placeholders; open items in `docs/LEGAL_ASSUMPTIONS.md`.
- Latest complete pytest result: 101 passed (71 existing + 30 new in `tests/test_phase64.py`).
- The Phase 6.3 390px advanced-order layout was verified in a real headless Chrome viewport and a defect was found and fixed (see PROJECT_STATUS).

## Next milestones

### Phase 6.5 - Commercial integrations
- Real email delivery
- Payment provider or finalized manual billing workflow
- Courier API integration

### Phase 6.6 - Production readiness
- PostgreSQL/production configuration, secrets, HTTPS, observability, backup/restore, security review, schedulers, and full release verification

### Phase 6.7 - Commercial launch
- Legal and billing signoff, pilot onboarding, courier/email acceptance testing, release candidate, incident runbook, and controlled launch
