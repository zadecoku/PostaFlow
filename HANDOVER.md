# PostaFlow Development Handover

## Handover purpose

This document is the resume point after Phase 6.5. It describes the verified implementation without starting Phase 6.6 or changing the product scope.

## Project state

- Product: Albanian multi-tenant Flask SaaS for order, customer, inventory, shipment, courier, return, expense, and financial management.
- Current phase: **Phase 6.5 completed** (branch `phase-6.5`, not yet committed)
- Next phase: **Phase 6.6 - Production readiness**
- Latest Alembic head: `5e7c9a2b4d18`
- Latest complete automated result: **158 passing tests**
- Local SQLite integrity: `ok` where verified
- Production status: **Not deployment-ready**

## Architecture

- Flask application factory in `app/__init__.py`
- Blueprints under `app/<module>/routes.py`
- SQLAlchemy models in `app/models.py`
- SQLite for local/development and PostgreSQL-compatible configuration for later deployment
- Flask-Login authentication
- Flask-WTF-style CSRF integration used by templates
- Alembic migrations under `migrations/versions/`
- Jinja templates under `app/templates/`
- Responsive Bootstrap-based Albanian UI with Lucide icons and Chart.js
- Central services:
  - `app/inventory_service.py`
  - `app/reporting_service.py`
  - `app/financial/service.py`
  - `app/subscriptions/service.py`
  - `app/tenant.py`
  - `app/timeutils.py`
  - `app/email_service.py`
  - `app/notification_service.py`, `app/support_service.py`, `app/onboarding_service.py`, `app/help/content.py` (Phase 6.4)

## Implemented modules

- Public landing, FAQ, registration, login, password recovery, and email verification
- Dashboard, customer management, product catalog, categories, suppliers, variants, and inventory
- Advanced order management, immutable item snapshots, duplicate, archive/restore, bulk operations, status history, and printing
- Courier management, shipment tracking/history, manifests, COD settlements, and return/restock workflows
- Expense management, uploads, financial overview, cash flow, and product profitability
- Reporting center with sales, customer, courier, COD, return, inventory, financial, and period-comparison analytics
- CSV, XLSX, HTML/PDF order summaries, and analytical CSV/XLSX/PDF exports
- Granular permissions, workspace switching, team invitations, and platform administration
- Subscription plans, trials, renewals, quotas, manual payments, and usage warnings

## Database and migration history

The migrations form this additive chain:

1. `0001_create_core_schema` - core schema
2. `e96a25d8fef8` - courier, shipment, and reconciliation
3. `c8a4d2f6b1e3` - finance, expense, audit, and return items
4. `b71c4a9d2e10` - membership and platform-admin hardening
5. `d4e6f82a9c31` - permission matrix and login limits
6. `e83a7c91d206` - subscription lifecycle
7. `f23b8a7d416c` - team invitations and audit
8. `c9a41e7d2f60` - business settings
9. `a61c9f3d7e24` - platform audit logs
10. `5f7c2a9e4b11` - authentication quota and email/password recovery tokens
11. `7a3d1c9e6b42` - customer, catalog, and inventory
12. `1c4e7a9d3b52` - advanced order management
13. `8b2f4d6a1c90` - notifications, email outbox, support tickets, onboarding
14. `5e7c9a2b4d18` - session versioning, legal acceptances, privacy data requests

Apply migrations explicitly:

```powershell
python -m flask --app run.py db upgrade
```

Back up `instance\postaflow.db` before upgrading an existing database. Do not use `flask db stamp` as a substitute for migrations.

## Authentication and authorization

- Login/logout, registration, password reset, email verification, and active-workspace selection
- Login attempts are rate-limited
- Protected routes require login
- Protected mutations require a membership/role permission
- Platform-admin identity is database-verified and separate from tenant membership roles
- Privileged platform actions are recorded in the platform audit log
- Signed-in users may only access businesses in active memberships

## Tenant isolation

- Tenant-owned queries and mutations must remain scoped to `business_id`
- Customer, order, product, variant, courier, shipment, settlement, return, expense, and report lookups must verify tenant ownership
- Workspace switching is membership-scoped
- Cross-tenant IDs must return denial or not-found behavior appropriate to the route
- Synthetic browser and pytest verification must not modify real business records

## Subscription enforcement

- Plan features and limits come from database JSON fields
- Central quota keys: monthly orders, active products, and team seats
- Expired subscriptions preserve viewing/export access but block new mutation resources
- Grandfathered businesses retain legacy access
- Downgrades do not delete existing records
- Trial expiration and renewal lifecycle status require explicit command/scheduler operation

## Inventory invariants

- Product and variant stock distinguish physical, reserved, and available stock
- Available stock is physical stock minus reserved stock
- Reservation, release, fulfillment, and adjustment operations are tenant/variant scoped
- Physical stock and reserved stock cannot become negative
- Reserved stock cannot exceed physical stock
- Fulfillment consumes a reservation exactly once
- Order status changes go through `order_status_service.transition`; shipment status changes sync the order through `sync_order_with_shipment` (shipment failed/cancelled/returned leave the order unchanged)
- Marking an order "returned" never changes stock; resellable items are restocked only when a return is approved in the Returns module (legacy order-level restocks are offset)
- Cancellation/release restores reserved quantities
- Order items preserve historical selling prices and purchase costs
- Archiving an order changes no inventory or financial totals
- Concurrent stock mutations use guarded compare-and-update behavior

## Financial calculation rules

- Monetary values use `Decimal` and `Numeric`
- Revenue is recognized only for delivered, non-cancelled orders
- Gross sales use historical unit-price snapshots
- Confirmed revenue excludes order discounts and processed refund amounts
- COGS uses historical unit-cost snapshots and returned quantities
- Courier transfers are cash settlement events, not revenue
- Settlement deductions do not duplicate operating expense records
- Operating profit deducts courier, commission, return, packaging, marketing, and recorded other expenses
- Outstanding COD is positive settlement discrepancy only
- Direct and courier cash flow are not aggregated twice
- MRR is a current-plan-price run-rate, not collected revenue or bank-balance data
- Reports are operational and not certified accounting, tax, or fiscal documents

## Phase 6.3 verification

- Latest complete pytest result: **71 passed**
- Existing 68-test baseline was expanded by 3 focused Phase 6.3 tests
- Focused reporting/export tests: **3 passed**
- Database migration `1c4e7a9d3b52` verified on local SQLite
- SQLite `PRAGMA integrity_check`: `ok`
- Synthetic browser verification covered report center, date filters, chart markup, order editing/duplication/bulk archive, and real CSV/XLSX/PDF responses
- CSV content, XLSX ZIP signatures, and PDF signatures were verified
- Historical order price/cost snapshots and archive invariants were covered

## Known limitations

- The 390px advanced-order layout was verified in Phase 6.4 with real headless Chrome viewport emulation; an overflow defect was fixed (see PROJECT_STATUS).
- Notification emails are recorded in `email_outbox` but never transmitted while `NOTIFICATION_EMAILS_ENABLED=false`.
- Legal pages are drafts pending professional review (`docs/LEGAL_ASSUMPTIONS.md`).
- CSP keeps `'unsafe-inline'` for styles and loads Bootstrap/Chart.js/Lucide/fonts from CDNs without SRI (Phase 7).
- Registration reveals whether an email already has an account ("Ekziston një llogari me këtë email."); recorded for Phase 7.
- One shipment per order; split/partial shipments and a packing-slip PDF are not implemented.
- Privacy deletion requests are recorded and answered manually; no automated retention/deletion exists until a policy is approved.
- Older tests write 76-byte test logos into `instance/uploads/1/logos` (pre-existing since Phase 5; the real database references none of them). They can be removed once confirmed; test upload folders should be isolated in a later cleanup.
- No real SMTP provider, payment processor, courier API, or production deployment is active.
- Invitation delivery and password recovery remain manual without a real mail sender.
- The public contact address remains hidden until `PUBLIC_CONTACT_EMAIL` is configured.
- PDF fonts depend on Windows Arial or DejaVuSans fallback; only Helvetica is guaranteed if neither is available.
- Reports are not certified accounting or fiscal reports.
- Subscription lifecycle persistence requires scheduled or manually executed expiration handling.
- No production security review or deployment hardening is complete.

## Unresolved cleanup

- Stop/verify the browser server and development ports before adding another server
- Remove only explicitly identified synthetic browser database/download/screenshot artifacts; none are needed for application operation
- Confirm whether stale project status text mentions removed or superseded limitations
- Do not delete existing backups or the local SQLite database

## Remaining roadmap

This is the intended continuation sequence, not an instruction to implement beyond the next requested milestone.

### Phase 6.4 - Notifications, Help Center & Legal Pages (completed)
- See DEVELOPMENT_PLAN.md "Phase 6.4 completed"
- Schedule `generate-notifications` and `purge-email-outbox` once a scheduler exists (Phase 6.6)

### Phase 6.5 - Final verification & commercial readiness (completed)
- See DEVELOPMENT_PLAN.md "Phase 6.5 completed" and `docs/OPERATIONS.md`

### Phase 6.6 - Production readiness
- PostgreSQL migration and backup/restore verification (SQLite `backup-db` exists)
- Production settings, secrets, HTTPS, monitoring (health check, log redaction and startup checks exist)
- Scheduler for `expire-subscriptions`, `generate-notifications`, `purge-email-outbox`, `backup-db`
- Queue/background work and data retention (retention needs an approved policy)
- Load smoke tests and release rollback plan

### Phase 6.7 - Commercial integrations (moved from 6.5)
- Real email provider and invitation/password notification delivery
- Payment provider integration or a formally finalized manual confirmation workflow
- Courier API integration and webhook/status synchronization
- Configured production public contact and support channels
- Paid plan enforcement with verified provider events

### Phase 7 - Independent security audit
- External security review, dependency audit, penetration test, MFA, stricter CSP

### Commercial launch (after Phase 7)
- Final legal review and real privacy/terms/cookies
- Pilot onboarding and customer support procedures
- Verified billing, renewal, suspension, and cancellation behavior
- Courier and email provider acceptance tests
- Production backup, restore, observability, and incident-response runbook
- Release candidate signoff and controlled business launch

## Claude Code resume instructions

1. Start in `C:\Users\Personal\Desktop\PostaFlow`
2. Read `PROJECT_STATUS.md`, `DEVELOPMENT_PLAN.md`, and this handover before editing
3. Do not start implementation until the next user explicitly requests a phase or task
4. Do not change source code or database records during handover-only requests
5. Run only focused tests first:
   ```powershell
   python -m pytest -q tests/test_phase65.py tests/test_phase65_rbac.py
   ```
6. For full verification:
   ```powershell
   python -m pytest -q
   ```
7. Apply migrations explicitly:
   ```powershell
   python -m flask --app run.py db upgrade
   ```
8. Preserve historical order snapshots, Decimal calculations, tenant isolation, subscription enforcement, and inventory invariants
9. Use synthetic/isolated databases for browser verification
10. Stop temporary servers and remove only explicitly named synthetic artifacts
11. Update `PROJECT_STATUS.md` and `DEVELOPMENT_PLAN.md` after implementation, not before
12. Do not present a feature as complete without tests or browser evidence

## Required pre-change checks

- Check `git status`
- Check likely ports before starting a server
- Confirm the selected SQLite/PostgreSQL configuration
- Back up an existing database before migrations
- Re-read the relevant route, service, model, migration, and test file
