# Security checklist

- Passwords use Werkzeug secure password hashing.
- CSRF is enabled for normal forms.
- Session cookies are HTTP-only and SameSite=Lax.
- Production secrets come from environment variables.
- Tenant-owned records are scoped by `business_id`.
- Set `SESSION_COOKIE_SECURE=true` behind HTTPS.
- Set `FLASK_ENV=production` and a strong `SECRET_KEY`.
- Real courier, email, and payment integrations require separate authorized configuration.
- Phase 6.4: notifications are scoped to business and user, re-checked against permissions on read; notification links must be internal root-relative paths.
- Phase 6.4: all state changes (mark read, preferences, onboarding dismiss, ticket actions) are POST with CSRF; GET requests do not mutate.
- Phase 6.4: notification emails are never sent unless `NOTIFICATION_EMAILS_ENABLED=true` and SMTP is configured; the development outbox view returns 404 outside `APP_ENV=development`.
- Phase 6.4: support tickets are tenant-isolated (foreign IDs return 404), rate-limited (10 tickets / 60 messages per user per hour), length-limited and autoescaped; platform-admin replies, internal notes and updates are audited.
- Known gap: no security headers / CSP yet; CDN assets would need allow-listing (Phase 6.6).
