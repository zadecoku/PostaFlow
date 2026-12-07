# Project status

## Implemented
- Runnable Flask MVP
- Multi-tenant database and authorization foundation
- Login, logout, registration, and workspace creation
- Dashboard with operational KPIs
- Customer, product, inventory, and order CRUD
- Seed command
- Docker and test configuration
- Responsive visual system, Albanian labels, tenant-scoped dashboard charts, and 7/14/30-day/month filters
- Safe, opt-in demo seeding with fictional historical order data
- Courier CRUD, tenant tariffs, default fees, and courier performance
- Shipment creation, status history, duplicate prevention, CSV/Excel exports, and printable manifests
- Manual COD settlement with Decimal financial calculations, settlement items, discrepancies, and CSV/XLSX import
- Returned-shipment registration with restocking approval and inventory restoration only after approved resale condition
- Dashboard metrics for shipment, settlement, courier, and return activity
- Expense CRUD, category and monthly analysis, secure uploads, pagination, audit logging, and exports
- Centralized Decimal financial engine for revenue, COGS, profit, operating profit, settlements, and cash flow
- Financial overview, cash-flow view, product profitability, and sales report center
- Professional PDF sales reports with business and period details
- Public landing page responsive layout corrected for 320px–1920px viewports
- Phase 6.4: notification center and preferences, email outbox with send gate, help center, support tickets, onboarding checklist, draft legal pages
- Phase 6.5: order/shipment/return integrity, bulk courier assignment, batch packing list, security headers and CSP, session hardening, RBAC/tenant matrix, reporting consistency checks, terms acceptance records, privacy data requests, health check, backups CLI

## Responsive public-page verification
- Root cause: the landing page relied on a large desktop `container`/hero grid with fixed 60px gaps and large 42–68px typography. The 680px breakpoint then removed the illustration instead of scaling it, while Bootstrap container behavior and the rotated illustration could contribute to unexpected viewport width issues.
- Corrections: public containers now use explicit 1320px maximum widths, horizontal padding, `minmax(0,...)` grid tracks, responsive `clamp()` typography, reduced vertical spacing, scalable illustration sizing, and single-column layouts at tablet/mobile widths. Login and registration branding now use the same visible brand mark.
- Verified browser widths: 320px, 375px, 390px, 768px, 1024px, 1280px, 1366px, 1440px, and 1920px. No horizontal overflow was observed in Playwright measurements.
- Zoom/oversized CSS verification: 80%, 100%, 125%, 150%, and 200% styles were checked at 375px width without additional horizontal overflow.
- Regression coverage: public landing rendering and CSS layout-contract assertions are included in pytest.

## Authentication-state regression fix
- Root cause: `base.html` selects the authenticated application shell whenever `current_user.is_authenticated` and the endpoint is not `public.home`. Login and registration templates override only `public_content`, so authenticated visits to either auth route rendered the shell while their form block was never displayed, producing an empty dashboard layout. Auth routes did not redirect signed-in users, and the landing navigation always displayed login/registration actions regardless of authentication state.
- Corrections: authenticated GET and POST requests to `/auth/login` and `/auth/register` now redirect to the dashboard. The landing navigation switches to “Shko te paneli” for signed-in users. The existing `logout_user()` session clearing behavior is retained.
- Verification: regression tests cover unauthenticated forms, authenticated GET/POST redirects, no duplicate registration, state-aware landing navigation, logout session clearing, and protected-route redirects after logout. Browser checks used separate loopback origins (`127.0.0.1` and `127.0.0.2`) as isolated cookie contexts; auth and unauth states were verified independently. The final full pytest suite passed (21 tests); the Flask development server was stopped and port 5000 verified closed.

## Sidebar navigation update
- Reorganized implemented destinations under Përmbledhje, Shitjet, Logjistika, Katalogu, Financat, and Analitika. Native collapsible groups automatically open for the active route; the nav list scrolls independently while profile and logout remain in the fixed sidebar footer.
- Removed the duplicate “Performanca e produkteve” link: its destination was identical to “Fitimi dhe rentabiliteti,” which already presents product profitability analytics. Unimplemented administration and support routes are intentionally not exposed.
- Regression coverage checks each of the 13 displayed destinations returns successfully and its group opens for the active page. Browser checks navigated all 13 links successfully, confirmed active-group expansion and manual collapse/expand, and verified the mobile menu/footer at 390px width; at a 500px viewport height, the navigation scrolled independently while the footer remained visible. Full test suite: 22 passed.

## Phase 5 SaaS implementation
- Authorization: permission matrix enforced by tenant routes; platform-admin identity is database-verified and separate from tenant roles; active user, business, and membership are checked on protected access. Login failures are rate-limited with HMAC-derived identifiers. Workspace switching is tenant-scoped.
- Subscriptions: configurable Starter, Professional, and Business prices/features/user caps; 14-day trials; renewal requests and payment history; duplicate references rejected; expired subscriptions are read-only but keep permitted viewing/export and renewal access. Existing businesses retain grandfathered access.
- Team: single-use hashed invitations, role assignment, permission overrides, deactivation, subscription user-cap enforcement, and tenant activity history. Invitations are shown as secure links because no email sender is configured.
- Business settings: business/contact profile, logo upload validation and private tenant-scoped serving, default courier, currency safeguards, timezone-aware reporting, and password change with session invalidation.
- Platform administration: business listing and suspension/reactivation, trial extensions, plan configuration, manual payment confirmation/rejection, current-plan-price run-rate, and privileged-action audit history. MRR is explicitly an estimate of active monthly plan value, not collected or recognized revenue.
- Public landing page: responsive product sections, FAQ, database-backed plan prices/features, and authentication-aware calls to action. A contact link is displayed only when `PUBLIC_CONTACT_EMAIL` is configured; no contact address or customer claim is fabricated.

## Database and migration verification
- Startup does not create schema implicitly; upgrades are applied with Alembic. `flask db stamp` is not used as a substitute for schema migration.
- Fresh and synthetic-existing database upgrades are tested through head `a61c9f3d7e24`. Migrations `e83a7c91d206`, `f23b8a7d416c`, `c9a41e7d2f60`, and `a61c9f3d7e24` add subscription, team, business-settings, and platform-audit structures.
- Before upgrading the local development database, a new verified backup was created at `instance\\postaflow.pre-phase5-admin-20261128.db`. The source and backup passed SQLite integrity checks.
- The local database is now at `a61c9f3d7e24 (head)`. All records in the 23 pre-existing tables compared equal to the backup; existing counts remain 1 business, 1 user, 1 membership, 31 orders, 8 products, and 8 customers. The additive migrations created one grandfathered subscription and one Europe/Tirane settings record for the existing business.

## Phase 6.4 verification
- Complete automated suite: **101 passed** (71 existing + 30 Phase 6.4 tests). One existing assertion was updated: `test_sidebar_navigation_links_routes_and_active_groups` previously required that "Qendra e ndihmës" be absent because no help center existed; it now requires the help link to be present and every new support-group link to return 200 and open its navigation group.
- Migration `8b2f4d6a1c90` applied to the local database after a verified backup; all 37 pre-existing tables compared identical to the backup; `integrity_check` ok; 0 FK violations.
- Browser verification used an isolated synthetic SQLite database (seeded demo account) and real headless Chrome viewport emulation via the DevTools protocol at 320, 390, 768 and 1280 px: landing, help index/search/article, legal pages, registration, dashboard, notifications, preferences, support list/new/detail, onboarding, orders list and order detail — 65 checks, no document-level horizontal overflow, `innerWidth` equal to the requested width in every case. A support ticket was created and mark-all-read cleared the badge. The synthetic database, browser profile, screenshots and server were removed; ports 5055/9333 verified closed.
- **Phase 6.3 390px limitation resolved:** the measurement showed `/orders/` at 390px widened the document to 694px (and the new preferences page to 351px at 320px). Root cause: Bootstrap `.visually-hidden` labels (absolutely positioned) inside wide tables escaped the `.table-responsive` scroller because it was not a containing block, so mobile browsers zoomed the page out. Fixed with `.table-responsive { position: relative; }`; re-measured with no overflow.
- Browser verification also found that seed-created businesses can lack a `business_settings` row, which made the throttled scan skip them. The scan and onboarding dismiss now create the row lazily (same pattern as the settings page); covered by a regression test.

## Phase 6.5 verification
- Additive migration `5e7c9a2b4d18` adds `users.session_version`, `legal_acceptances` and `data_requests`. Rehearsed on a copy of the verified backup `instance/postaflow.pre-phase6.5-20261207.db` (downgrade restores the copy exactly), then applied: 41 of 42 data tables identical row by row, `users` changed only by the new column (all existing columns unchanged), `integrity_check` ok, no FK violations. `alembic_version` (`8b2f4d6a1c90` → `5e7c9a2b4d18`) checked separately.
- Order, shipment and return integrity: one order-status service (`app/order_status_service.py`) owns transitions, stock release/fulfilment and activity records. Shipment status keeps the order in sync (handed to courier / in transit → shipped, delivered → delivered); a "delivered" shipment no longer bypasses fulfilment. Marking an order "returned" no longer restocks; stock comes back only when a return is approved in the Returns module, with legacy restocks offset so nothing is counted twice. Bulk and single status changes never return a 500 on stock errors.
- Features: bulk courier assignment (`/shipments/bulk`, up to 100 orders, all-or-nothing), batch packing list (`/orders/packing-list`), SKU/variant/notes on the packing slip, return form uses order snapshots.
- Defects fixed: finance role could export customers/products without view permission; dashboard low-stock KPI ignored reserved stock and variants; duplicate/missing status translations; formula injection in several exports (numbers now stay numeric); raw exception text in reconciliation; manifest/inventory export timezones and delivery address; off-by-one-day expense/settlement period filter in the financial engine; outstanding COD list using a different period basis than its total; shipment creation without order-status check; same-product return lines skipping restock.
- Security: CSP with per-request nonce and security headers, inline handlers moved to `static/js/app.js`, session cleared on login/invitation acceptance, POST-only logout, `session_version` ends other sessions after password change/reset or account closure, 10 MB request limit, expense document signature check, server-side import previews, new rate limits, unified password rule (10+ characters with a letter and a digit; password change keeps its 12-character minimum), Albanian error pages without technical details.
- RBAC and tenant matrix for all six roles, platform-admin routes and foreign-tenant ids (`tests/test_phase65_rbac.py`); controlled financial dataset with HTML = CSV = XLSX checks (`tests/test_phase65_reporting.py`).
- Legal and privacy: versioned legal documents (`app/legal.py`), required terms checkbox with per-version acceptance records, optional re-acceptance (`LEGAL_ACCEPTANCE_ENFORCED`, default off), "Privatësia dhe të dhënat" page with own-account JSON export and access/deletion/closure requests, platform-admin queue `/platform-admin/data-requests` (audited; closure = reversible deactivation; **nothing is deleted**).
- Operations: `/healthz`, log redaction of emails/tokens, production startup checks, `flask backup-db`, `docs/OPERATIONS.md`, permission checks resolved once per request (orders page 25 → 16 queries, dashboard 59 → 44).
- Browser verification: headless Chrome (CDP) at 390/768/1280 px on 20 changed or key pages: no CSP violations, no JS errors, icons and charts render, no horizontal overflow (two pre-existing overflow defects found and fixed: orders filter bar at 768 px, products heading buttons at 390 px).
- Latest complete pytest result: 158 passed.
- Existing tests changed (rule changes approved for Phase 6.5, no assertion weakened): `test_app.py` order-workflow test now expects stock to stay at 1 after marking an order "returned" (restock happens only via an approved return); logout tests use POST and assert GET → 405; registration posts send the terms checkbox; the invitation test first asserts the weak password is refused; the migration test expects head `5e7c9a2b4d18`.

## Latest verification
- Phase 6.3 reporting completion and critical regression suite: **71 passed**.
- Focused Phase 6.3 reporting/export additions: **3 passed**.
- Database migration `1c4e7a9d3b52` was applied to the local database; `PRAGMA integrity_check` remained `ok`.
- Browser verification used an isolated synthetic SQLite database and demo account. The report center, customer/courier/COD/return/inventory/financial views, analytics chart markup, and business-timezone date filters were verified at runtime. Live downloads returned HTTP 200 with CSV content, XLSX ZIP signatures, and PDF signatures; sales CSV totals and customer repeat-purchase values matched the rendered synthetic dataset.
- Browser workflows also verified order editing after shipment removal, order duplication, and bulk archiving against the synthetic database. Historical prices and archived totals remained intact. PDF, CSV, and XLSX report endpoints were checked for actual response types and non-empty content.
- Mobile CSS verification confirmed that narrow order pages keep the wide table inside a `.table-responsive` container and no longer hide table columns at 400px. The current browser automation viewport control did not switch the managed browser's `innerWidth` away from 1024px, so 390px managed-browser layout capture remained unverified and is recorded below rather than presented as successful.
- The isolated synthetic browser database, seed script, screenshots/download artifacts, and temporary server were removed or stopped before finalizing this checkpoint.
- Phase 6.2 expanded automated suite: **54 passed**.
- Focused Phase 6.2 regression verification: **11 passed**.
- Complete post-regression suite: **64 passed**.
- Database migration `7a3d1c9e6b42` was applied to the verified local database and `PRAGMA integrity_check` remained `ok`.
- Browser verification used a separate synthetic SQLite database: customer search/list, inventory dashboard, and catalog navigation were checked; the inventory page had no document-level horizontal overflow at 390px CSS width. The temporary server and database were removed.
- Critical browser regression verification used another isolated synthetic database: demo subscription initialization, variant creation, stock adjustment, import preview, and import confirmation were verified. The synthetic database and import file were removed.
- Phase 6.1 full automated suite: **51 passed**.
- Database migration `5f7c2a9e4b11` was applied to the verified local database and `PRAGMA integrity_check` remained `ok`.
- Browser verification used a separate synthetic SQLite database and demo account. Subscription usage, desktop/mobile layouts, login, registration, and generic forgot-password confirmation were verified; the temporary server and synthetic database were removed.
- Pylance syntax checks and diagnostics for the changed Python modules reported no syntax errors or diagnostics.
- Fresh and synthetic-existing migration tests passed; the local database passed `PRAGMA integrity_check`.
- Browser checks on isolated synthetic databases exercised public pricing, authenticated and unauthenticated navigation, login/register behavior, logout/protected-route redirect, tenant settings, platform business/plan/audit pages, trial extension, subscription payment requests, employee invitation creation/acceptance, active-workspace switching, and role-based denial of team access in a workspace without that permission.
- Landing page viewport checks: 320, 375, 390, 768, 1024, 1280, 1366, 1440, and 1920 CSS px, with no horizontal overflow or clipped main content. CSS zoom emulation at 80%, 100%, 125%, 150%, and 200% at a narrow viewport also showed no horizontal overflow.
- Dashboard, settings, business administration, plan administration, and audit pages were checked at 320, 390, 768, and 1280 CSS px with no document-level horizontal overflow. The isolated browser server was stopped after verification.

## Remaining work and limitations
- The reporting center now includes customer analytics, repeat purchase rates, courier performance, outstanding COD settlements, partial/damaged return analytics, inventory valuation and movements, financial integration, period comparisons, chart markup, and CSV/XLSX/PDF exports. External font availability is limited to Windows Arial or a DejaVuSans system font, with Helvetica fallback.
- The 390px advanced-order layout was verified and corrected in Phase 6.4.
- Notification emails are recorded but not transmitted (send gate off; no real provider). Notification generation needs the CLI or page loads until a scheduler exists.
- Legal pages are drafts requiring professional legal review (`docs/LEGAL_ASSUMPTIONS.md`).
- Outside-scope defects recorded, not changed: the dashboard low-stock KPI uses `stock_quantity <= minimum_stock` (ignores reserved stock and variants, unlike the inventory page and notifications); the `status_sq` filter has duplicate keys (`pending`, `confirmed`, `rejected`).
- No security headers/CSP yet; CDN assets disclose visitor IPs to third parties.
- Bulk courier assignment and complete printable packing-list workflows remain future implementation items.
- Variant-aware order creation, editing, duplication, reservation, fulfillment, and historical snapshots are implemented. Shipment/return UI presentation remains limited to existing associated order items.
- Browser verification was synthetic and no real business records were modified.
- No mail provider, password-reset delivery, automated invitation email, real payment processor, courier API, or public deployment is configured.
- SMTP settings are configurable, but no real provider or paid integration is activated. Development email previews are session-only and disabled outside development.
- Trial expiration is enforced on access; the `expire-subscriptions` command is available to persist lifecycle status until a scheduler is configured.
- The public contact section remains hidden until a real `PUBLIC_CONTACT_EMAIL` is supplied.
- Reports remain limited to implemented report types. PostaFlow is not a certified accounting or fiscalization system, and the MRR metric is not a bank balance or payment-receipt figure.
- Production security review, production database/secrets, deployment hardening, and any paid integrations remain future phases.

## Requires external configuration
- Real courier APIs
- Email delivery
- Payment providers
- Production PostgreSQL and secrets
