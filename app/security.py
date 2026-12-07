"""HTTP security hardening: headers, CSP nonce, error pages and rate limits.

This is defence in depth for Phase 6.5, not a substitute for the independent
security audit planned for Phase 7.
"""
import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from flask import current_app, render_template, request

from .extensions import db

logger = logging.getLogger("postaflow.security")

CDN_SCRIPT_SOURCES = ("https://cdn.jsdelivr.net", "https://unpkg.com")
CDN_STYLE_SOURCES = ("https://cdn.jsdelivr.net", "https://fonts.googleapis.com")
FONT_SOURCES = ("https://fonts.gstatic.com",)

ERROR_MESSAGES = {
    400: ("Kërkesë e pavlefshme", "Kërkesa nuk mund të përpunohej. Kontrolloni të dhënat dhe provoni përsëri."),
    401: ("Hyrja kërkohet", "Hyni në llogari për të vazhduar."),
    403: ("Qasje e ndaluar", "Nuk keni leje për këtë faqe ose veprim."),
    404: ("Faqja nuk u gjet", "Faqja ose regjistrimi që kërkuat nuk ekziston ose nuk ju përket."),
    405: ("Veprim i palejuar", "Ky veprim nuk lejohet në këtë mënyrë."),
    409: ("Konflikt", "Veprimi nuk u krye sepse të dhënat u ndryshuan ndërkohë. Provoni përsëri."),
    413: ("Skedari është shumë i madh", "Skedari ose formulari tejkalon madhësinë e lejuar."),
    429: ("Shumë kërkesa", "Keni bërë shumë përpjekje. Prisni pak dhe provoni përsëri."),
    500: ("Gabim i brendshëm", "Ndodhi një gabim i papritur. Provoni përsëri; nëse vazhdon, kontaktoni mbështetjen."),
}


def csp_nonce():
    """Per-request nonce (stored on the request, never shared between requests)."""
    environ = request.environ
    nonce = environ.get("postaflow.csp_nonce")
    if nonce is None:
        nonce = secrets.token_urlsafe(16)
        environ["postaflow.csp_nonce"] = nonce
    return nonce


def content_security_policy(nonce):
    return "; ".join((
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}' " + " ".join(CDN_SCRIPT_SOURCES),
        # Inline style attributes remain (documented; removal planned for Phase 7).
        "style-src 'self' 'unsafe-inline' " + " ".join(CDN_STYLE_SOURCES),
        "font-src 'self' " + " ".join(FONT_SOURCES),
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "form-action 'self'",
        "base-uri 'self'",
        "object-src 'none'",
    ))


def apply_security_headers(response):
    headers = response.headers
    policy = content_security_policy(csp_nonce())
    header = (
        "Content-Security-Policy-Report-Only"
        if current_app.config.get("CSP_REPORT_ONLY") else "Content-Security-Policy"
    )
    headers.setdefault(header, policy)
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if current_app.config.get("APP_ENV") == "production":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if response.mimetype == "text/html" and request.endpoint not in {None, "static"}:
        # Authenticated pages may contain business data: do not store them in caches.
        from flask_login import current_user
        if current_user.is_authenticated:
            headers.setdefault("Cache-Control", "no-store")
    return response


def render_error(code):
    title, message = ERROR_MESSAGES.get(code, ERROR_MESSAGES[500])
    try:
        return render_template("errors/error.html", code=code, title=title, message=message), code
    except Exception:  # never let the error page itself fail
        return f"{code} {title}", code


def handle_http_exception(error):
    code = error.code or 500
    if code not in ERROR_MESSAGES:
        return error
    if code == 401:
        return error
    return render_error(code)


def handle_internal_error(error):
    """500 page for unhandled exceptions: generic text plus a log reference."""
    reference = uuid.uuid4().hex[:12]
    original = getattr(error, "original_exception", None) or error
    logger.error("Unhandled error ref=%s endpoint=%s", reference, request.endpoint, exc_info=original)
    try:
        db.session.rollback()
    except Exception:
        pass
    title, message = ERROR_MESSAGES[500]
    try:
        return render_template("errors/error.html", code=500, title=title, message=message,
                               reference=reference), 500
    except Exception:
        return f"500 {title} (ref {reference})", 500


def init_security(app):
    app.config.setdefault("CSP_REPORT_ONLY", False)
    app.jinja_env.globals["csp_nonce"] = csp_nonce
    app.after_request(apply_security_headers)
    for code in ERROR_MESSAGES:
        if code in (401, 500):
            continue
        app.register_error_handler(code, handle_http_exception)
    app.register_error_handler(500, handle_internal_error)


# --- Generic rate limiting (reuses the login_attempts table) ---------------

def rate_limit_key(bucket, value):
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    return hmac.new(secret, f"{bucket}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()


def rate_limited(bucket, max_attempts, window_seconds, identity=None):
    """Record one attempt for (bucket, identity) and report whether the limit is hit.

    `identity` defaults to the client IP. Only this bucket's expired rows are
    purged, so buckets with different windows never interfere.
    """
    from .models import LoginAttempt

    key = rate_limit_key(bucket, identity if identity is not None else (request.remote_addr or "unknown"))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(seconds=window_seconds)
    LoginAttempt.query.filter(LoginAttempt.bucket_key == key, LoginAttempt.attempted_at < cutoff).delete(
        synchronize_session=False
    )
    count = LoginAttempt.query.filter(LoginAttempt.bucket_key == key,
                                      LoginAttempt.attempted_at >= cutoff).count()
    if count >= max_attempts:
        db.session.commit()
        return True
    db.session.add(LoginAttempt(bucket_key=key, attempted_at=now))
    db.session.commit()
    return False


def secure_password(password, min_length=10):
    """Shared password rule for new passwords: length, a letter and a digit."""
    return (
        isinstance(password, str)
        and len(password) >= min_length
        and len(password) <= 256
        and any(character.isalpha() for character in password)
        and any(character.isdigit() for character in password)
    )


# --- Sessions ---------------------------------------------------------------

def start_user_session(user, keep=None):
    """Sign a user in on a fresh session (prevents session fixation).

    `keep` lists session keys to carry over (e.g. a pending invitation token).
    """
    from flask import session
    from flask_login import login_user

    carried = {key: session.get(key) for key in (keep or ()) if session.get(key) is not None}
    session.clear()
    session.update(carried)
    session["session_version"] = user.session_version or 0
    session.permanent = True
    login_user(user)


def end_user_session():
    from flask import session
    from flask_login import logout_user

    logout_user()
    session.clear()


def bump_session_version(user):
    """Invalidate every existing session of this user (password change/reset)."""
    user.session_version = (user.session_version or 0) + 1
