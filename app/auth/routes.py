from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from flask import Blueprint, abort, current_app, render_template, request, redirect, url_for, flash, session
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import IntegrityError
from ..extensions import db
from ..models import (
    BusinessSettings, User, Business, Role, BusinessMembership, LoginAttempt,
    EmailVerificationToken, PasswordResetToken,
)
from ..subscriptions.service import create_trial_subscription
from ..email_service import EmailService, verification_email, password_reset_email

from ..legal import record_acceptance
from ..security import bump_session_version, end_user_session, rate_limited, secure_password, start_user_session

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _login_bucket_key(kind, value):
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    digest = hmac.new(secret, f"{kind}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()
    return digest


def _login_bucket_keys(email):
    normalized_email = (email or "").strip().lower()
    return (
        _login_bucket_key("email", normalized_email),
        _login_bucket_key("ip", request.remote_addr or "unknown"),
    )


def _login_rate_limited(email_key, ip_key, now):
    window_seconds = current_app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"]
    cutoff = now - timedelta(seconds=window_seconds)
    LoginAttempt.query.filter(LoginAttempt.attempted_at < cutoff).delete(synchronize_session=False)
    email_count = LoginAttempt.query.filter_by(bucket_key=email_key).filter(
        LoginAttempt.attempted_at >= cutoff
    ).count()
    ip_count = LoginAttempt.query.filter_by(bucket_key=ip_key).filter(
        LoginAttempt.attempted_at >= cutoff
    ).count()
    return (
        email_count >= current_app.config["LOGIN_RATE_LIMIT_EMAIL_MAX"]
        or ip_count >= current_app.config["LOGIN_RATE_LIMIT_IP_MAX"]
    )


def _record_login_failure(email_key, ip_key, now):
    db.session.add_all((
        LoginAttempt(bucket_key=email_key, attempted_at=now),
        LoginAttempt(bucket_key=ip_key, attempted_at=now),
    ))
    db.session.commit()


def _token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _email_action_rate_limited(email, now):
    normalized_email = (email or "").strip().lower()
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    email_key = hmac.new(
        secret,
        f"email-action:{normalized_email}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    ip_key = hmac.new(
        secret,
        f"email-action-ip:{request.remote_addr or 'unknown'}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    window = int(current_app.config.get("EMAIL_RATE_LIMIT_WINDOW_SECONDS", 900))
    cutoff = now - timedelta(seconds=window)
    LoginAttempt.query.filter(LoginAttempt.attempted_at < cutoff).delete(synchronize_session=False)
    email_count = LoginAttempt.query.filter_by(bucket_key=email_key).filter(
        LoginAttempt.attempted_at >= cutoff
    ).count()
    ip_count = LoginAttempt.query.filter_by(bucket_key=ip_key).filter(
        LoginAttempt.attempted_at >= cutoff
    ).count()
    limit = int(current_app.config.get("EMAIL_RATE_LIMIT_MAX", 5))
    if email_count >= limit or ip_count >= limit:
        return True, email_key, ip_key
    return False, email_key, ip_key


def _record_email_action(email_key, ip_key, now):
    db.session.add_all((
        LoginAttempt(bucket_key=email_key, attempted_at=now),
        LoginAttempt(bucket_key=ip_key, attempted_at=now),
    ))
    db.session.commit()


def _secure_password(password):
    return secure_password(password)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        email_key, ip_key = _login_bucket_keys(email)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if _login_rate_limited(email_key, ip_key, now):
            db.session.commit()
            flash("Shumë përpjekje hyrjeje. Provoni përsëri më vonë.", "error")
            return render_template("auth/login.html"), 429
        user = User.query.filter_by(email=email).first()
        if user and user.active and user.check_password(request.form.get("password", "")):
            if user.email_verified_at is None:
                _record_login_failure(email_key, ip_key, now)
                flash("Email-i nuk është verifikuar. Kërkoni një email të ri verifikimi.", "warning")
                return render_template(
                    "auth/login.html",
                    unverified_email=email,
                ), 403
            LoginAttempt.query.filter_by(bucket_key=email_key).delete(synchronize_session=False)
            db.session.commit()
            pending_invitation = session.get("pending_team_invitation")
            start_user_session(user)
            if pending_invitation:
                return redirect(url_for("team.accept_invitation", token=pending_invitation))
            return redirect(url_for("dashboard.index"))
        _record_login_failure(email_key, ip_key, now)
        flash("Email-i ose fjalëkalimi nuk është i saktë.", "error")
    return render_template("auth/login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        if rate_limited("register-ip", current_app.config.get("REGISTER_RATE_LIMIT_MAX", 5), 3600):
            flash("Shumë regjistrime nga kjo lidhje. Provoni përsëri më vonë.", "error")
            return render_template("auth/register.html"), 429
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        password_confirmation = request.form.get("password_confirmation", "")
        business_name = request.form.get("business_name", "").strip()
        if not all((name, email, password, business_name)) or not secure_password(password):
            flash("Plotësoni të gjitha fushat. Fjalëkalimi duhet të ketë të paktën 10 karaktere, një shkronjë dhe një numër.", "error")
            return render_template("auth/register.html")
        if password_confirmation and password != password_confirmation:
            flash("Fjalëkalimi dhe konfirmimi nuk përputhen.", "error")
            return render_template("auth/register.html")
        if request.form.get("accept_terms") != "yes":
            flash("Për të krijuar llogarinë duhet të pranoni Kushtet e përdorimit dhe Politikën e abonimit.", "error")
            return render_template("auth/register.html")
        owner_role = Role.query.filter_by(name="owner").first()
        if not owner_role:
            owner_role = Role(name="owner")
            db.session.add(owner_role)
            db.session.flush()
        business = Business(name=business_name)
        user = User(name=name, email=email)
        user.set_password(password)
        db.session.add_all((business, user))
        db.session.flush()
        db.session.add(BusinessMembership(business_id=business.id, user_id=user.id, role_id=owner_role.id))
        db.session.add(BusinessSettings(
            business_id=business.id,
            timezone="Europe/Tirane",
        ))
        create_trial_subscription(business.id, actor_user_id=user.id)
        record_acceptance(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Ekziston një llogari me këtë email.", "error")
            return render_template("auth/register.html")
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
            hours=int(current_app.config.get("EMAIL_VERIFICATION_TOKEN_HOURS", 24))
        )
        db.session.add(EmailVerificationToken(
            user_id=user.id,
            token_hash=_token_digest(token),
            expires_at=expires_at,
        ))
        db.session.commit()
        verification_url = url_for("auth.verify_email", token=token, _external=True)
        subject, text, html = verification_email(user.name, verification_url)
        EmailService().send(user.email, subject, text, html)
        session.pop("active_business_id", None)
        flash("Llogaria u krijua. Kontrolloni email-in për të verifikuar adresën.", "success")
        return redirect(url_for("auth.verification_status", email=email))
    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    # POST + CSRF token: a third-party page cannot sign the user out.
    end_user_session()
    return redirect(url_for("public.home"))


@auth_bp.route("/verify/<token>")
def verify_email(token):
    if not token or len(token) > 128:
        abort(404)
    record = EmailVerificationToken.query.filter_by(token_hash=_token_digest(token)).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if record is None:
        abort(404)
    if record.used_at is not None:
        flash("Kjo lidhje verifikimi është përdorur tashmë.", "warning")
        return redirect(url_for("auth.login"))
    if record.expires_at <= now:
        flash("Lidhja e verifikimit ka skaduar. Kërkoni një lidhje të re.", "error")
        return redirect(url_for("auth.verification_status"))
    record.used_at = now
    record.user.email_verified_at = now
    db.session.commit()
    flash("Email-i u verifikua me sukses. Mund të hyni tani.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/verification-status")
def verification_status():
    email = request.args.get("email", "").strip().lower()
    return render_template("auth/verification_status.html", email=email)


@auth_bp.route("/verification/resend", methods=["GET", "POST"])
def resend_verification():
    if request.method == "GET":
        return render_template("auth/resend_verification.html")
    email = request.form.get("email", "").strip().lower()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    limited, email_key, ip_key = _email_action_rate_limited(email, now)
    if limited:
        db.session.commit()
        flash("Kërkesa u kufizua. Provoni përsëri më vonë.", "error")
        return render_template("auth/resend_verification.html"), 429

    user = User.query.filter_by(email=email).first()
    if user and user.active and user.email_verified_at is None:
        EmailVerificationToken.query.filter_by(user_id=user.id, used_at=None).update(
            {"used_at": now}
        )
        token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(
            hours=int(current_app.config.get("EMAIL_VERIFICATION_TOKEN_HOURS", 24))
        )
        db.session.add(EmailVerificationToken(
            user_id=user.id,
            token_hash=_token_digest(token),
            expires_at=expires_at,
        ))
        db.session.flush()
        verification_url = url_for("auth.verify_email", token=token, _external=True)
        subject, text, html = verification_email(user.name, verification_url)
        _record_email_action(email_key, ip_key, now)
        EmailService().send(user.email, subject, text, html)
    else:
        _record_email_action(email_key, ip_key, now)
    flash("Nëse adresa ekziston dhe kërkon verifikim, u dërgua një lidhje e re.", "success")
    return redirect(url_for("auth.verification_status", email=email))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        return render_template("auth/forgot_password.html")
    email = request.form.get("email", "").strip().lower()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    limited, email_key, ip_key = _email_action_rate_limited(email, now)
    if limited:
        db.session.commit()
        return render_template("auth/forgot_password_confirmation.html"), 429

    user = User.query.filter_by(email=email).first()
    if user and user.active:
        PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update(
            {"used_at": now}
        )
        token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(
            minutes=int(current_app.config.get("PASSWORD_RESET_TOKEN_MINUTES", 30))
        )
        db.session.add(PasswordResetToken(
            user_id=user.id,
            token_hash=_token_digest(token),
            expires_at=expires_at,
        ))
        db.session.flush()
        reset_url = url_for("auth.reset_password", token=token, _external=True)
        subject, text, html = password_reset_email(user.name, reset_url)
        _record_email_action(email_key, ip_key, now)
        EmailService().send(user.email, subject, text, html)
    else:
        _record_email_action(email_key, ip_key, now)
    return render_template("auth/forgot_password_confirmation.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if not token or len(token) > 128:
        abort(404)
    record = PasswordResetToken.query.filter_by(token_hash=_token_digest(token)).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if record is None:
        abort(404)
    if record.used_at is not None:
        flash("Kjo lidhje rivendosjeje është përdorur tashmë.", "warning")
        return redirect(url_for("auth.login"))
    if record.expires_at <= now:
        flash("Lidhja e rivendosjes ka skaduar. Kërkoni një lidhje të re.", "error")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirmation = request.form.get("password_confirmation", "")
        if not _secure_password(password):
            flash("Fjalëkalimi duhet të ketë të paktën 10 karaktere, një shkronjë dhe një numër.", "error")
            return render_template("auth/reset_password.html", token=token)
        if password != confirmation:
            flash("Fjalëkalimi dhe konfirmimi nuk përputhen.", "error")
            return render_template("auth/reset_password.html", token=token)
        record.used_at = now
        record.user.set_password(password)
        bump_session_version(record.user)
        db.session.commit()
        logout_user()
        session.clear()
        flash("Fjalëkalimi u rivendos me sukses. Hyni me fjalëkalimin e ri.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token)


@auth_bp.route("/dev-email-preview")
def dev_email_preview():
    if current_app.config.get("APP_ENV") != "development":
        abort(404)
    previews = session.get("email_previews", [])
    return render_template("auth/email_preview.html", previews=previews)


@auth_bp.route("/workspace/<int:business_id>", methods=["POST"])
@login_required
def select_business(business_id):
    membership = BusinessMembership.query.join(Business).filter(
        BusinessMembership.user_id == current_user.id,
        BusinessMembership.business_id == business_id,
        BusinessMembership.active.is_(True),
        Business.active.is_(True),
    ).first()
    if membership is None:
        abort(403)
    session["active_business_id"] = membership.business_id
    return redirect(url_for("dashboard.index"))
