# PostaFlow Development Handover

## Handover purpose

This document is the resume point after the Phase 7 audit and the starting point for every developer on the project. Setup instructions are in [README.md](README.md).

Where `PROJECT_STATUS.md`, `DEVELOPMENT_PLAN.md`, `docs/ARCHITECTURE.md` or `docs/SECURITY_CHECKLIST.md` disagree with this document, this document is correct. They still describe the pre-audit state and are updated in Phase 8.9 (the checklist's configuration error in Phase 8.2).

## Project state

- Product: Albanian multi-tenant Flask SaaS for order, customer, inventory, shipment, courier, return, expense, and financial management.
- Phase 6.5: **completed and committed** (`224fb81`)
- Phase 7 technical audit (7.1-7.6): **completed**, with 74 findings and no code changes
- Next phase: **Phase 8.1 - Test infrastructure and schema consistency**. **Not started**; it needs the project owner's approval
- Latest Alembic head: `5e7c9a2b4d18`
- Latest complete automated result: **158 passing tests**. The audit found defects these tests do not cover, so a green run is not proof of correctness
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

These are the intended rules. The audit found cases where reservations, fulfillment and cancellation break them; see work package 8.3.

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

These are the intended rules. The audit found that refunds, cost of goods, revenue totals and outstanding COD do not always follow them; see work packages 8.4 and 8.5. Do not rely on these figures for real decisions yet.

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

## Phase 7 audit summary

The audit covered architecture, security, data and financial integrity, performance and accessibility, and production readiness. It produced 74 findings, identified as `AUD-<section>-<number>`.

| Section | Area | High | Medium | Low-Medium | Low | Total |
|---|---|---|---|---|---|---|
| 7.1 (`AUD-71`) | Architecture and code quality | 6 | 7 | - | 9 | 22 |
| 7.2 (`AUD-72`) | Security, authentication, tenant isolation | 2 | 4 | 1 | 5 | 12 |
| 7.3 (`AUD-73`) | Database, inventory, financial integrity | 5 | 6 | - | 2 | 13 |
| 7.4 (`AUD-74`) | Performance, UI/UX, accessibility | 3 | 9 | - | 4 | 16 |
| 7.5 (`AUD-75`) | Dependencies, testing, production readiness | 1 | 9 | - | 1 | 11 |
| **Total** | | **17** | **35** | **1** | **21** | **74** |

44 of them are confirmed defects. The rest are configuration weaknesses, risks, technical debt, documentation errors, operational requirements and one optional improvement.

Main root causes:

- Business rules are duplicated in route handlers instead of living in shared services.
- Stock reservations are tracked per product, not per order.
- Revenue, refunds and COD have no single agreed definition.
- Tests mostly use one customer and one order, and build their schema from the models instead of the migrations.

What the audit did not cover: PostgreSQL behavior, real concurrent load, screen readers, the text inside generated PDFs, and security advisories for most dependencies. The local database has no shipments, returns, settlements, variants or expenses, so checks on that data proved nothing.

## Remediation roadmap (Phase 8)

Nothing in Phase 8 has started. Work packages run in this order, and each one needs the project owner's approval before it starts and a review when it ends. Every finding has one owning work package.

| Work package | Scope | Findings |
|---|---|---|
| **8.1** Test infrastructure and schema consistency | Isolated test files, foreign-key enforcement, model/migration agreement, rollback policy | AUD-71-21, 73-10, 75-05, 75-06, 75-07 |
| **8.2** Security and configuration hardening | Safe production defaults, registration, sessions, invitations, rate limits, log redaction, image-library update | AUD-71-07, 71-08, 71-14, 71-19, 72-01 to 72-12, 75-01 |
| **8.3** Inventory and reservation integrity | Reservations owned by orders, repeated lines, edit/cancel/fulfil, money input, shipment transitions, duplicate submission | AUD-71-05, 71-06, 71-11, 71-12, 73-01 to 73-05, 73-11, 74-13 |
| **8.4** Financial engine and refunds | One revenue definition, refund lifecycle, cost of goods, report agreement and query efficiency | AUD-71-01, 71-02, 73-06, 73-07, 73-12, 74-01, 74-02 |
| **8.5** COD and settlements | Outstanding balance per order, partial payments, expense source links | AUD-71-04, 73-08, 73-09 |
| **8.6** Database constraints and data reconciliation | Constraints, return limits, PostgreSQL-safe timestamps and lengths, legacy data plan | AUD-71-03, 71-09, 71-10, 73-13 |
| **8.7** Performance | Exports, inventory page, notification scan, scheduled-task isolation | AUD-74-03, 74-04, 74-05, 75-10 |
| **8.8** UI/UX and accessibility | Form data kept after errors, confirmations, labels, contrast, focus, tables and charts | AUD-74-07 to 74-12, 74-14 to 74-16 |
| **8.9** Dependencies, code quality, documentation | Reproducible installs, full advisory review, cleanup, CDN strategy, document updates | AUD-71-13, 71-15 to 71-18, 71-20, 71-22, 74-06, 75-02, 75-04 |
| **8.10** Regression and final verification | Full verification and acceptance report | Verifies all Phase 8 findings |
| **Phase 9** | Owned by Phase 9, see below | AUD-75-03, 75-08, 75-09, 75-11 |

The `.dockerignore` added with the GitHub preparation addresses AUD-71-07. The finding stays open until Phase 8.2 checks the actual build contents.

Dependencies to respect:

- 8.4 needs decisions on refunds, revenue recognition and shipping fees. 8.5 needs decisions on COD balances and expense links. 8.6 needs decisions on returns per shipment and historical data. Proposals exist, but **none of these decisions is approved yet**.
- Constraints (8.6) come after the logic fixes (8.3-8.5), so they do not block valid workflows.
- The notification scan during page loads stays on until the Phase 9 scheduler is running.
- Write the failing test before the fix. Never weaken a test; an expectation changes only with an approved business-rule change.

## Deferred roadmap (Phases 9-12)

- **Phase 9 - Infrastructure:** PostgreSQL, scheduler and background tasks, complete database and file backups, monitoring, recovery, container hardening
- **Phase 10 - Deployment:** deployment pipeline, domain, HTTPS, reverse proxy, production environment, off-site backups
- **Phase 11 - Pilot and integrations:** SMTP, pilot testing, courier and payment integrations
- **Phase 12 - Commercial launch:** pricing, support commitments, final legal documents, launch approval

Legal and privacy review must be finished before any pilot with real customer data, not left until Phase 12. Phase 9 cannot start before 8.1 and the PostgreSQL-related parts of 8.6 are done.

This replaces the older roadmap that listed Phases 6.6 and 6.7.

## Collaboration conventions

Branches and reviews:

- `main` is the default branch. Nobody pushes to it directly or force-pushes it.
- Use short-lived branches, one task each, named after the work: `phase-8.1/test-isolation`, `fix/aud-72-01`, `docs/setup`.
- Merge through a pull request reviewed by the other developer. Name the finding IDs it addresses, list the tests that were run, and say whether it contains a migration.
- Run the full test suite before asking for a review. There is no automated CI yet.
- Never rewrite published history.

Avoiding conflicts:

- Finish 8.1 before splitting work, because it changes the test setup everything else relies on.
- Agree who is working on a migration before creating one. Only one open branch at a time should add migrations, and `flask db heads` must show a single head before merging.
- Tell each other before large changes to `app/models.py`, `app/orders/routes.py` or `tests/test_app.py`.

Data and secrets:

- Each developer uses their own local database, created from the migrations and demo data. Never share or commit `instance/`, database files, uploads or `.env`.
- Never put real customer data in code, tests, issues, pull requests or screenshots.
- Demo credentials are for local development only.

## Historical data protection

- Do not change or delete historical records automatically. Every correction needs a written plan, a dry run that reports counts, and the project owner's explicit approval.
- Back up and verify the database before every migration (`python -m flask --app run.py backup-db`), and rehearse the migration on a copy first.
- `backup-db` copies the database only. Copy `instance/uploads/` separately.
- Recover by restoring a verified backup. Full migration downgrades are not reliable: only the two most recent steps were tested successfully.
- Never delete existing backups or the local SQLite database.
- The project owner's local database has known legacy inconsistencies (7 products, 17 orders and 8 opening-balance entries) and 36 unused test logos. They stay untouched until a decision is made in Phase 8.6.

## Known limitations

- The 390px advanced-order layout was verified in Phase 6.4 with real headless Chrome viewport emulation; an overflow defect was fixed (see PROJECT_STATUS).
- Notification emails are recorded in `email_outbox` but never transmitted while `NOTIFICATION_EMAILS_ENABLED=false`.
- Legal pages are drafts pending professional review (`docs/LEGAL_ASSUMPTIONS.md`).
- CSP keeps `'unsafe-inline'` for styles and loads Bootstrap/Chart.js/Lucide/fonts from CDNs without SRI (AUD-75-04, AUD-74-06).
- Account registration and sign-in have open security findings (Phase 8.2).
- One shipment per order; split/partial shipments and a packing-slip PDF are not implemented.
- Privacy deletion requests are recorded and answered manually; no automated retention/deletion exists until a policy is approved.
- The tests still write small test logos into `instance/uploads/1/logos` (AUD-75-05, Phase 8.1).
- Backups do not include uploaded files, and there is no monitoring beyond `/healthz` (AUD-75-08, AUD-75-11).
- The PostgreSQL driver is not in `requirements.txt`, and PostgreSQL has never been tested (AUD-75-03).
- `docs/OPERATIONS.md` says every migration has a tested downgrade. That is not correct (AUD-75-07).
- No real SMTP provider, payment processor, courier API, or production deployment is active.
- Invitation delivery and password recovery remain manual without a real mail sender.
- The public contact address remains hidden until `PUBLIC_CONTACT_EMAIL` is configured.
- PDF fonts depend on Windows Arial or DejaVuSans fallback; only Helvetica is guaranteed if neither is available.
- Reports are not certified accounting or fiscal reports.
- Subscription lifecycle persistence requires scheduled or manually executed expiration handling.
- The internal audit is complete, but its findings are not fixed. No external security review or deployment hardening has been done. Do not deploy the application or use it with real customer data.

## Unresolved cleanup

- Stop/verify the browser server and development ports before adding another server
- Remove only explicitly identified synthetic browser database/download/screenshot artifacts; none are needed for application operation
- Confirm whether stale project status text mentions removed or superseded limitations
- Do not delete existing backups or the local SQLite database

## Working instructions (developers and Claude Code)

1. Start in the repository root
2. Read this handover before editing; use `PROJECT_STATUS.md` and `DEVELOPMENT_PLAN.md` for feature history
3. Do not start implementation until the project owner explicitly approves a phase or task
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
