# PostaFlow

PostaFlow is a multi-tenant Flask SaaS MVP for Albanian businesses managing orders, customers, products, inventory, and profitability.

## Local setup

```powershell
cd C:\Users\Personal\Desktop\PostaFlow
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
$env:DEMO_MODE = "true"
python -m flask --app run.py db upgrade
python scripts\seed.py
python run.py
```

Open `http://127.0.0.1:5000`.

Email and recovery configuration is documented in `.env.example`. SMTP variables may remain empty for development previews; real providers are not activated. `APP_ENV=production` blocks development email previews.

Demo account: `demo@postaflow.local` / `demo1234`
Demo seeding is opt-in and only creates or extends its dedicated fictional account. It inserts missing sample records without changing existing businesses or demo records.
When demo seeding runs in development, it idempotently ensures the dedicated demo business has a trial subscription. Re-running the seed does not create duplicate subscriptions or extend an existing valid trial.

## Tests

```powershell
python -m pytest -q
```

## Database migrations

Apply schema revisions explicitly before starting the application:

```powershell
python -m flask --app run.py db upgrade
```

Before upgrading an existing SQLite database, stop the application and make a
recoverable copy of `instance\postaflow.db`. Do not use `flask db stamp` as a
substitute for applying migrations. Older migration downgrades can drop tables;
for recovery, restore the verified pre-upgrade backup rather than assuming a
downgrade will preserve business data.

## Docker

```powershell
Copy-Item .env.example .env
docker compose run --rm web flask --app run.py db upgrade
docker compose up --build
```
The local development server and Docker port are bound to `127.0.0.1` by default.

## Status
The MVP now includes courier management, shipment tracking and printable manifests, cash-on-delivery reconciliation, and approved returns/restocking workflows.

It also includes expense management, centralized Decimal financial calculations, financial and cash-flow dashboards, product profitability, and protected CSV, Excel, and PDF reports.

Phase 5 now includes granular tenant permissions, persistent login throttling, workspace membership validation, subscription trials and manual renewals, team invitations, business settings, platform administration, and database-driven public pricing.

Platform-administrator access is provisioned only through the local development CLI. To expose a support contact on the landing page, configure `PUBLIC_CONTACT_EMAIL`. Invitation delivery and subscription payment processing remain manual; no paid external service is activated.

## Phase 6.1 subscription and account security

- Subscription quotas are enforced centrally for monthly order creation, active products, and team seats. Limits come from `subscription_plans.usage_limits_json`; route handlers do not contain plan limits.
- The subscription dashboard shows plan, status, trial remaining time, billing period, usage, remaining allowances, 80/90/100% Albanian warnings, and renewal actions.
- Expired and suspended accounts preserve existing records and exports but block additional resource creation. Downgrades do not delete records.
- Newly registered accounts receive cryptographically random, hashed, expiring, single-use email-verification tokens. Existing accounts were marked verified by migration `5f7c2a9e4b11`; this is the explicit migration policy.
- Forgot-password and reset flows use hashed expiring one-time tokens, generic responses, configurable limits, secure password validation, and session invalidation.
- Email delivery is abstracted through SMTP configuration. Without SMTP credentials, development-only previews are stored in the current session and exposed only at `/auth/dev-email-preview` when `APP_ENV=development`.

## Phase 6.2 customer, catalog and inventory

- Customers support profiles, duplicate detection, tenant-scoped search/filter/pagination, archiving, restoration, purchase statistics, and CSV/Excel export.
- Product categories, suppliers, variants, product details, stock movement history, and inventory valuation are implemented.
- Inventory distinguishes physical, reserved, and available stock. Available stock is physical minus reserved; reservations are released on cancellation and consumed exactly once on shipment/fulfillment.
- Simple products remain supported; variants do not change historical order-item references.
- Product import/export supports CSV/XLSX preview and confirmation, formula protection, 2 MB/5000-row limits, and transactional batch quota checks.

## Phase 6.3 order management and reporting

- Orders have dedicated details, variant-aware creation and editing, immutable item snapshots, safe duplication, source tracking, archive/restore, activity history, pagination, and advanced filters.
- Order editing is restricted to statuses before shipment and rejects stale `edit_version` values. Reservation changes use the centralized inventory service.
- Printable HTML, packing slip, and PDF order summaries are available. PDF documents are operational summaries, not fiscal invoices.
- The reporting center includes sales, customer/repeat-purchase, courier, COD settlement, partial/damaged return, inventory valuation/movement, financial, period-comparison, source/city, and product/variant analytics.
- Analytical reports support protected CSV, XLSX, and PDF exports with selected business-timezone date ranges and spreadsheet formula protection.
- Reporting calculations use existing historical snapshots and do not revalue historical orders with current costs.

## Phase 6.4 notifications, help center and legal drafts

- In-app notification center with unread badge, read/unread state, mark-all-read and per-category preferences. Alerts: low stock (variant-aware available stock), delayed orders (`ORDER_DELAY_DAYS`, default 2), delayed shipments (`SHIPMENT_DELAY_DAYS`, default 5), outstanding COD, trial/period expiry at 7/3/1/0 days, and support replies.
- Run `python -m flask --app run.py generate-notifications` to scan all businesses (also triggered, throttled, when the dashboard or notification center opens).
- Notification emails are stored in `email_outbox`; nothing is sent unless `NOTIFICATION_EMAILS_ENABLED=true` and SMTP are configured. In development, previews are at `/notifications/dev-email-outbox`. Purge with `flask purge-email-outbox --days 30`.
- Help center at `/ndihme` with searchable Albanian articles, FAQ and contextual help from every module.
- Support tickets at `/support`; platform administrators manage them at `/platform-admin/support`.
- Onboarding checklist on the dashboard and at `/onboarding`.
- Draft legal pages: `/privatesia`, `/kushtet`, `/politika-e-abonimit`, `/anulimi`, `/cookies`. They require professional legal review; see `docs/LEGAL_ASSUMPTIONS.md`.

See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) and [PROJECT_STATUS.md](PROJECT_STATUS.md) for verified scope and remaining work. Production deployment is not enabled.

## Phase 6.5 final verification and commercial readiness

- Order status changes run through one service; shipment status keeps orders in sync; returned orders restock only through approved returns.
- Bulk courier assignment (`/shipments/bulk`) and batch packing list (`/orders/packing-list`) from the orders list bulk actions.
- Security headers with CSP nonce, POST-only logout, session invalidation after password changes, request size limit, rate limits and Albanian error pages.
- Registration requires accepting the (draft) legal documents; acceptance is stored per document version.
- "Privatësia dhe të dhënat" (profile menu): own-account JSON export and access/deletion/closure requests, handled by platform admins at `/platform-admin/data-requests`. No data is deleted.
- Operations: `GET /healthz`, `python -m flask --app run.py backup-db`, and `docs/OPERATIONS.md` (environment, scheduled jobs, backup/restore, limits).

## Financial formulas

- Gross sales: delivered order item quantity multiplied by historical item selling-price snapshots.
- Discounts: order-level discounts are shown separately and deducted from confirmed revenue.
- Refunds: processed return-item refund amounts; courier transfers are never revenue.
- COGS: historical item cost snapshots, reduced by returned quantities.
- Gross profit: confirmed revenue minus COGS.
- Operating profit: gross profit minus operating expenses, courier commissions, return expenses, and explicit recorded deductions.
- Profit margin: estimated operating profit divided by confirmed revenue.
- Outstanding courier payments: positive settlement discrepancies only.
- Funds received: actual transferred settlement amounts, with direct non-shipment collected payments shown separately in cash flow.

PostaFlow is an operational management and analytics system, not a certified accounting or fiscalization system.
