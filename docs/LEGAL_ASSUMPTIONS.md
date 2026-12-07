# Legal drafts — open assumptions (updated Phase 6.5)

> **Professional legal review is required before commercial launch.** The public pages
> `/privatesia`, `/kushtet`, `/politika-e-abonimit`, `/anulimi` and `/cookies` are
> **drafts**. Each carries a visible "DRAFT" banner and renders `[Për t'u plotësuar]`
> wherever a fact is not yet decided. Nothing in them should be read as final legal text.

## What the drafts state (verified against the implementation on 2026-12-04)

| Statement in draft | Source in code |
|---|---|
| Passwords stored only as secure hashes | `User.set_password` (Werkzeug) |
| Verification / reset tokens hashed, expiring, single-use | `EmailVerificationToken`, `PasswordResetToken`, `auth/routes.py` |
| Login attempts stored as HMAC-derived email/IP identifiers with timestamp | `auth/routes.py` `_login_bucket_key`, `LoginAttempt` |
| Only one cookie: Flask `session` (HttpOnly, SameSite=Lax), lasting until logout or at most 12 hours (`SESSION_LIFETIME_HOURS`); no remember-me | `app/__init__.py` config; `security.start_user_session` |
| No analytics/advertising cookies or third-party trackers | templates (`base.html`) |
| CDN assets (jsDelivr, unpkg, Google Fonts) receive the visitor IP | `base.html` `<link>`/`<script>` tags |
| No payment processor, courier API or email provider active | `.env.example`, `email_service.py`, `NOTIFICATION_EMAILS_ENABLED=false` |
| 14-day trial; manual renewal; each confirmed renewal adds one calendar month | `subscriptions/service.py` (`TRIAL_LENGTH_DAYS`, `start_or_extend_paid_period`) |
| Expiry keeps data viewable/exportable, blocks new records; downgrades delete nothing | `subscription_allows`, `enforce_quota` |
| Suspension blocks member access | `tenant.current_business` (`Business.active`) |
| No self-service account/business deletion; access, deletion and closure requests are recorded and handled manually; closure = reversible deactivation | no deletion routes exist; `app/privacy/routes.py`, `platform_admin.update_data_request` |
| Acceptance of terms, privacy and subscription policy recorded per document version with time and HMAC-derived IP identifier | `app/legal.py`, `legal_acceptances` |
| Uploads (logos, expense documents) stored privately per tenant | `settings/routes.py`, `expenses/routes.py` (`instance/uploads/<business_id>`) |
| Reports/PDFs are operational, not fiscal documents | README, `orders` print views |

## Unresolved items (must be decided before launch)

1. **Legal entity** — company name, NIPT, registered address (`LEGAL_ENTITY_NAME`, `LEGAL_NIPT`, `LEGAL_ADDRESS`).
2. **Privacy contact / DPO** — `PRIVACY_CONTACT_EMAIL`; whether a DPO is required.
3. **Applicable law** — confirm the Albanian personal-data-protection law currently in force, legal bases per processing purpose, and the controller/processor split (a data processing agreement with each business).
4. **Hosting** — provider, server location, any cross-border transfer and safeguards.
5. **Sub-processors** — decide whether to self-host Bootstrap/Lucide/Inter fonts (removes third-party IP disclosure) or list the CDNs as recipients.
6. **Retention periods** — per category: accounts, business data after cancellation, login attempts, audit logs, email outbox (`purge-email-outbox` exists, default 30 days, run manually), support tickets.
7. **Data-subject requests** — Phase 6.5 records requests in-app and offers a self-service JSON export of the user's own account data. Still open: identity verification, response time, what a fulfilled deletion request means for business records, and the retention policy that would allow any deletion.
8. **Refunds** — refund policy for manual payments, VAT treatment and fiscal invoicing of subscription payments.
9. **Cancellation** — formal cancellation procedure and notice period (today: no auto-renewal; expiry at period end).
10. **Price changes** — advance notice rule for plan price/limit changes made in platform admin.
11. **Suspension** — grounds, notice and appeal procedure.
12. **Liability** — limitation of liability, warranties, force majeure, governing law and jurisdiction.
13. **Terms acceptance** — Phase 6.5 records acceptance per document version at registration (accounts created earlier have no record and were not backfilled). Re-acceptance after a text change exists but is off (`LEGAL_ACCEPTANCE_ENFORCED=false`) until the texts are final. Current versions: terms and subscription `2026-12-04-draft`, privacy `2026-12-07-draft`.
14. **Cookie banner** — not shown because only a strictly necessary cookie is used; confirm with counsel, especially regarding CDN requests.
