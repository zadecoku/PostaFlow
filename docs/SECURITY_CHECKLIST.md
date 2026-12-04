# Security checklist

- Passwords use Werkzeug secure password hashing.
- CSRF is enabled for normal forms.
- Session cookies are HTTP-only and SameSite=Lax.
- Production secrets come from environment variables.
- Tenant-owned records are scoped by `business_id`.
- Set `SESSION_COOKIE_SECURE=true` behind HTTPS.
- Set `FLASK_ENV=production` and a strong `SECRET_KEY`.
- Real courier, email, and payment integrations require separate authorized configuration.
