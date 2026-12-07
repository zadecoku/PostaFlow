# PostaFlow — Operations guide (Phase 6.5)

Local/staging operations reference. PostaFlow is **not deployed publicly** and
real email delivery remains **disabled**. This document describes what an
operator must configure; it is not a production certification (the independent
security audit is Phase 7).

## 1. Environment and secrets

| Variable | Purpose | Production rule |
|---|---|---|
| `APP_ENV` | `development` / `production` | `production` enables HSTS and startup checks |
| `SECRET_KEY` | Signs sessions, CSRF tokens, rate-limit keys | ≥ 32 random characters; app refuses to start otherwise |
| `DATABASE_URL` | SQLAlchemy URI | SQLite today; PostgreSQL migration is a later phase |
| `SESSION_COOKIE_SECURE` | HTTPS-only cookie | Must be `true` (startup check) |
| `SESSION_LIFETIME_HOURS` | Session lifetime | Default 12 |
| `MAX_UPLOAD_MB` | Request size limit (413 above it) | Default 10 |
| `CSP_REPORT_ONLY` | CSP rollback switch | Keep `false` |
| `LEGAL_ACCEPTANCE_ENFORCED` | Force re-acceptance of changed legal texts | Keep `false` until legal review |
| `LOG_LEVEL` | Logging level | `INFO` |
| `NOTIFICATION_EMAILS_ENABLED` | Transmit notification emails | Keep `false`; if ever `true`, `APP_BASE_URL` must be `https://` (startup check) |
| `SMTP_*` | SMTP settings | Leave empty until delivery is approved |
| `DEMO_MODE` | Demo data | Must be `false` (startup check) |
| `LEGAL_*`, `PRIVACY_CONTACT_EMAIL` | Legal placeholders | Fill only with confirmed facts |

Never commit `.env`, databases, backups or `instance/` (all git-ignored).
Debug mode must be off in production (startup check).

## 2. Security controls in place (Phase 6.5)

- Response headers: CSP with per-request nonce, `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy`, `Cross-Origin-Opener-Policy`, HSTS in production,
  `Cache-Control: no-store` on signed-in HTML pages.
- CSP allows scripts only from self, the nonce, `cdn.jsdelivr.net` (Bootstrap,
  Chart.js) and `unpkg.com` (Lucide); styles keep `'unsafe-inline'` because of
  existing inline `style=` attributes (removal planned for Phase 7). No SRI yet.
- Sessions: new session on login and invitation acceptance (fixation), POST-only
  logout that clears the whole session, `session_version` ends all other sessions
  after a password change/reset or account closure.
- Rate limits (stored in `login_attempts`): login, email actions, registration
  (5/h per IP), team invitations (20/h per business), invitation acceptance
  (10/15 min per IP), password change (5/15 min per user), subscription payment
  requests (5/h per business), privacy requests (5/day per user), support tickets.
- Error pages (400/403/404/405/409/413/429/500) contain no technical details; a
  500 shows a reference id that is also written to the log.
- Logs mask email addresses and long tokens.

## 3. Health check

`GET /healthz` → `200 {"status": "ok"}` or `503 {"status": "unavailable"}`.
Public, no details, suitable for a load balancer or uptime probe.

## 4. Scheduled jobs

PostaFlow has no built-in scheduler. Run these with cron / Task Scheduler /
a platform scheduler (`flask --app app <command>`):

| Command | Frequency | Purpose |
|---|---|---|
| `expire-subscriptions` | daily | Marks ended trials/periods as expired |
| `generate-notifications` | every 15–60 min | Low stock, delays, COD, trial alerts (pages also scan lazily every 15 min) |
| `purge-email-outbox --days 30` | daily | Removes old outbox rows (emails are never sent while delivery is disabled) |
| `backup-db` | daily (before deployments too) | Verified SQLite backup |

## 5. Backup and restore (SQLite)

Backup: `flask --app app backup-db [--dest PATH]` creates
`instance/backups/postaflow-YYYYMMDD-HHMMSS.db` with the SQLite online backup
API, runs `PRAGMA integrity_check` on the copy and never overwrites a file.
Copy backups off the machine; keep them out of git.

Restore (manual, with the app stopped):
1. Make a backup of the current database first (`backup-db`).
2. Copy the chosen backup over the database file.
3. Run `flask --app app db upgrade` (no-op when already at head).
4. Check `PRAGMA integrity_check` and `PRAGMA foreign_key_check`, then start the app and open `/healthz`.

Schema changes: always take a verified backup, rehearse the migration on a copy,
compare row counts/hashes of all existing tables, then apply. Migrations are
additive; each has a tested `downgrade`.

## 6. Limits and large data

| Area | Limit |
|---|---|
| Request/upload | `MAX_UPLOAD_MB` (10 MB) |
| Product import | 2 MB, 5000 rows; preview stored server-side for 1 hour |
| Reconciliation import | 2 MB, 5000 rows |
| Expense documents | 5 MB, PDF/PNG/JPEG with matching file signature |
| Bulk courier assignment / packing list | 100 orders per batch |
| Sales PDF | 200 most recent rows (CSV/XLSX contain all rows) |

## 7. Not yet in place (deferred)

PostgreSQL migration, real scheduler and monitoring, SMTP/payment/courier
integrations, self-hosted front-end assets with SRI, removal of inline styles
from the CSP, MFA, dependency audit and penetration test (Phase 7), automated
retention/deletion (requires an approved policy).
