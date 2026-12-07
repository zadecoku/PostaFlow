import os
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal
from zoneinfo import ZoneInfo
import click
from flask import Flask, g, render_template
from dotenv import load_dotenv
from .extensions import db, migrate, login_manager, csrf
from .models import User
from .security import init_security


# Albanian labels for stored status values (one key per value; checked by tests).
STATUS_LABELS = {
    # Orders
    "new": "E re",
    "confirmed": "Konfirmuar",
    "preparing": "Në përgatitje",
    "ready": "Gati për dërgesë",
    "shipped": "Dërguar",
    "delivered": "Dorëzuar",
    "returned": "Kthyer",
    "cancelled": "Anuluar",
    # Shared workflow states
    "pending": "Në pritje",
    "approved": "E aprovuar",
    "rejected": "E refuzuar",
    # Payment status and methods
    "collected": "Arkëtuar",
    "not_specified": "Pa specifikuar",
    "cash": "Para në dorë",
    "bank": "Transfertë bankare",
    "card": "Kartë",
    "cod": "Pagesë në dorëzim",
    # Shipments
    "handed_to_courier": "Dorëzuar korrierit",
    "in_transit": "Në tranzit",
    "failed": "Dështuar",
    # Settlements
    "draft": "Draft",
    "partial": "Pjesërisht",
    "settled": "E rakorduar",
    # Subscriptions
    "trialing": "Në periudhë prove",
    "active": "Aktiv",
    "expired": "I skaduar",
    "grandfathered": "Qasje e ruajtur",
    # Returns: product condition and refund status
    "unknown": "E panjohur",
    "resalable": "E rishitshme",
    "damaged": "E dëmtuar",
    "missing": "Mungon",
    "not_requested": "Pa rimbursim",
    "processed": "I përfunduar",
}


def create_app(config_object=None):
    load_dotenv()
    app = Flask(__name__, instance_relative_config=True)
    app_environment = os.getenv("APP_ENV", "development").strip().lower()
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "development-only-secret"),
        APP_ENV=app_environment,
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///postaflow.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv(
            "SESSION_COOKIE_SECURE",
            "true" if app_environment == "production" else "false",
        ).lower() == "true",
        WTF_CSRF_TIME_LIMIT=None,
        DEMO_MODE=os.getenv("DEMO_MODE", "false").lower() == "true",
        ALLOW_SUPER_ADMIN_PROVISIONING=os.getenv(
            "ALLOW_SUPER_ADMIN_PROVISIONING", "false"
        ).lower() == "true",
        LOGIN_RATE_LIMIT_WINDOW_SECONDS=int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "900")),
        LOGIN_RATE_LIMIT_EMAIL_MAX=int(os.getenv("LOGIN_RATE_LIMIT_EMAIL_MAX", "5")),
        LOGIN_RATE_LIMIT_IP_MAX=int(os.getenv("LOGIN_RATE_LIMIT_IP_MAX", "20")),
        EMAIL_VERIFICATION_TOKEN_HOURS=int(os.getenv("EMAIL_VERIFICATION_TOKEN_HOURS", "24")),
        PASSWORD_RESET_TOKEN_MINUTES=int(os.getenv("PASSWORD_RESET_TOKEN_MINUTES", "30")),
        EMAIL_RATE_LIMIT_WINDOW_SECONDS=int(os.getenv("EMAIL_RATE_LIMIT_WINDOW_SECONDS", "900")),
        EMAIL_RATE_LIMIT_MAX=int(os.getenv("EMAIL_RATE_LIMIT_MAX", "5")),
        SMTP_HOST=os.getenv("SMTP_HOST", "").strip(),
        SMTP_PORT=int(os.getenv("SMTP_PORT", "587")),
        SMTP_USERNAME=os.getenv("SMTP_USERNAME", "").strip(),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD", ""),
        SMTP_FROM=os.getenv("SMTP_FROM", "").strip(),
        SMTP_USE_TLS=os.getenv("SMTP_USE_TLS", "true").lower() == "true",
        PUBLIC_CONTACT_EMAIL=os.getenv("PUBLIC_CONTACT_EMAIL", "").strip(),
        # Phase 6.4: notification emails are never transmitted unless explicitly enabled.
        NOTIFICATION_EMAILS_ENABLED=os.getenv("NOTIFICATION_EMAILS_ENABLED", "false").lower() == "true",
        APP_BASE_URL=os.getenv("APP_BASE_URL", "").strip(),
        ORDER_DELAY_DAYS=int(os.getenv("ORDER_DELAY_DAYS", "2")),
        SHIPMENT_DELAY_DAYS=int(os.getenv("SHIPMENT_DELAY_DAYS", "5")),
        # Legal draft placeholders: rendered as "[Për t'u plotësuar]" until configured.
        LEGAL_ENTITY_NAME=os.getenv("LEGAL_ENTITY_NAME", "").strip(),
        LEGAL_NIPT=os.getenv("LEGAL_NIPT", "").strip(),
        LEGAL_ADDRESS=os.getenv("LEGAL_ADDRESS", "").strip(),
        PRIVACY_CONTACT_EMAIL=os.getenv("PRIVACY_CONTACT_EMAIL", "").strip(),
        # Phase 6.5 hardening
        MAX_CONTENT_LENGTH=int(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=int(os.getenv("SESSION_LIFETIME_HOURS", "12"))),
        CSP_REPORT_ONLY=os.getenv("CSP_REPORT_ONLY", "false").lower() == "true",
        LEGAL_ACCEPTANCE_ENFORCED=os.getenv("LEGAL_ACCEPTANCE_ENFORCED", "false").lower() == "true",
        LOG_LEVEL=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
    if config_object:
        app.config.from_object(config_object)
    if app.config["APP_ENV"] == "production":
        secret_key = app.config.get("SECRET_KEY")
        if not isinstance(secret_key, str) or len(secret_key) < 32:
            raise RuntimeError("Production requires a strong SECRET_KEY of at least 32 characters.")
        if not app.config["SESSION_COOKIE_SECURE"]:
            raise RuntimeError("Production requires SESSION_COOKIE_SECURE=true.")
        if app.config["DEMO_MODE"]:
            raise RuntimeError("Demo mode must remain disabled in production.")

    from .operations import configure_logging, production_checks
    production_checks(app)
    configure_logging(app)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        from flask import session
        user = db.session.get(User, int(user_id))
        if not user or not user.active:
            return None
        # A password change/reset increments session_version; older sessions end.
        if session.get("session_version", 0) != (user.session_version or 0):
            return None
        return user

    init_security(app)

    @app.cli.command("provision-platform-admin")
    @click.option("--email", prompt=True)
    @click.option("--name", prompt=True)
    def provision_platform_admin(email, name):
        if app.config["APP_ENV"] != "development" or not app.config["ALLOW_SUPER_ADMIN_PROVISIONING"]:
            raise click.ClickException(
                "Platform administrator provisioning is disabled; enable it only in local development."
            )
        normalized_email = email.strip().lower()
        user = User.query.filter_by(email=normalized_email).first()
        if user is None:
            password = click.prompt("Password (minimum 14 characters)", hide_input=True, confirmation_prompt=True)
            if len(password) < 14:
                raise click.ClickException("The platform administrator password must contain at least 14 characters.")
            user = User(name=name.strip(), email=normalized_email)
            user.set_password(password)
            user.email_verified_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.session.add(user)
        user.platform_admin = True
        user.active = True
        db.session.commit()
        click.echo("Platform administrator provisioned.")

    @app.cli.command("expire-subscriptions")
    def expire_subscriptions():
        from .models import BusinessSubscription
        from .subscriptions.service import refresh_subscription_state

        candidates = BusinessSubscription.query.filter(
            BusinessSubscription.status.in_(("trialing", "active", "cancelled"))
        ).all()
        expired_count = sum(refresh_subscription_state(item) for item in candidates)
        db.session.commit()
        click.echo(f"Expired subscriptions: {expired_count}")

    @app.cli.command("generate-notifications")
    def generate_notifications():
        from .notification_service import generate_all

        # url_for needs a request context to build internal notification links.
        with app.test_request_context("/"):
            created = generate_all()
        click.echo(f"Notifications created: {created}")

    @app.cli.command("backup-db")
    @click.option("--dest", default=None, help="Dosja e kopjeve (parazgjedhur: instance/backups).")
    def backup_db(dest):
        """Create a verified SQLite backup (never overwrites)."""
        from .operations import backup_sqlite
        try:
            target = backup_sqlite(app, dest)
        except RuntimeError as exc:
            raise click.ClickException(str(exc))
        click.echo(f"Kopja u krijua dhe u verifikua: {target.name}")

    @app.cli.command("purge-email-outbox")
    @click.option("--days", default=30, show_default=True, type=click.IntRange(min=0))
    def purge_email_outbox(days):
        from datetime import timedelta
        from .models import EmailOutbox

        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
        removed = EmailOutbox.query.filter(EmailOutbox.created_at < cutoff).delete(synchronize_session=False)
        db.session.commit()
        click.echo(f"Email outbox entries removed: {removed}")

    from .auth.routes import auth_bp
    from .dashboard.routes import dashboard_bp
    from .customers.routes import customers_bp
    from .products.routes import products_bp
    from .orders.routes import orders_bp
    from .public.routes import public_bp
    from .couriers.routes import couriers_bp
    from .shipments.routes import shipments_bp
    from .reconciliation.routes import reconciliation_bp
    from .returns.routes import returns_bp
    from .expenses.routes import expenses_bp
    from .financial.routes import financial_bp
    from .reports.routes import reports_bp
    from .platform_admin.routes import platform_admin_bp
    from .subscriptions.routes import subscriptions_bp
    from .team.routes import team_bp
    from .settings.routes import settings_bp
    from .notifications.routes import notifications_bp
    from .help.routes import help_bp
    from .support.routes import support_bp
    from .privacy.routes import privacy_bp
    from .onboarding.routes import onboarding_bp
    from .tenant import SubscriptionAccessError
    from .subscriptions.service import SubscriptionQuotaError
    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(couriers_bp)
    app.register_blueprint(shipments_bp)
    app.register_blueprint(reconciliation_bp)
    app.register_blueprint(returns_bp)
    app.register_blueprint(expenses_bp)
    app.register_blueprint(financial_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(platform_admin_bp)
    app.register_blueprint(subscriptions_bp)
    app.register_blueprint(team_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(help_bp)
    app.register_blueprint(support_bp)
    app.register_blueprint(onboarding_bp)
    app.register_blueprint(privacy_bp)
    from .operations import ops_bp
    app.register_blueprint(ops_bp)
    from .privacy.routes import enforce_legal_acceptance
    app.before_request(enforce_legal_acceptance)

    @app.errorhandler(SubscriptionAccessError)
    def handle_subscription_access_error(error):
        return render_template(
            "errors/subscription_access.html",
            message=error.description,
        ), error.code

    @app.errorhandler(SubscriptionQuotaError)
    def handle_subscription_quota_error(error):
        return render_template(
            "errors/subscription_access.html",
            message=error.description,
        ), error.code

    @app.context_processor
    def inject_navigation():
        from flask import g
        from .tenant import membership_has_permission
        business = getattr(g, "business", None)
        membership = getattr(g, "membership", None)
        can_manage_subscription = (
            membership_has_permission(membership, "manage_subscription")
            if membership else False
        )
        can_manage_team = (
            membership_has_permission(membership, "manage_team")
            if membership else False
        )
        can_manage_settings = (
            membership_has_permission(membership, "manage_settings")
            if membership else False
        )
        unread_notifications = 0
        if membership is not None:
            from .notification_service import unread_count
            unread_notifications = unread_count(membership)
        from flask import request, url_for
        from .help.content import context_slug
        help_slug = context_slug(request.blueprint) if request else None
        contextual_help_url = (
            url_for("help.article", slug=help_slug) if help_slug else url_for("help.index")
        )
        return {
            "contextual_help_url": contextual_help_url,
            "unread_notifications": unread_notifications,
            "current_business": business,
            "can_manage_subscription": can_manage_subscription,
            "can_manage_team": can_manage_team,
            "can_manage_settings": can_manage_settings,
        }

    @app.template_filter("money")
    def format_money(value, currency="ALL"):
        amount = Decimal(str(value or 0))
        formatted = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        if formatted.endswith(",00"):
            formatted = formatted[:-3]
        return f"{formatted} {'lekë' if currency == 'ALL' else currency}"

    @app.template_filter("sqdate")
    def format_date(value, include_time=False):
        if not value:
            return "—"
        if isinstance(value, date) and not isinstance(value, datetime):
            return value.strftime("%d/%m/%Y")
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        business = getattr(g, "business", None)
        settings = getattr(business, "settings", None)
        zone = ZoneInfo(settings.timezone if settings and settings.timezone else "Europe/Tirane")
        value = value.astimezone(zone)
        return value.strftime("%d/%m/%Y %H:%M" if include_time else "%d/%m/%Y")

    @app.template_filter("status_sq")
    def translate_status(value):
        return STATUS_LABELS.get(value, value or "—")

    return app
