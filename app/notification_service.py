"""In-app notifications: generation, de-duplication, permission-aware delivery.

Notifications are stored per recipient (business, user). Duplicate alerts are
prevented by the unique constraint on (business_id, user_id, dedupe_key);
each generator encodes an "episode" in the key so an alert is raised once
per episode (e.g. once per order status, once per trial threshold).
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from flask import current_app, render_template, url_for
from sqlalchemy import false, func, or_
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .inventory_service import low_stock_items
from .models import (
    Business, BusinessMembership, BusinessSettings, BusinessSubscription, CourierSettlement,
    EmailOutbox, MembershipPermission, Notification, NotificationPreference, Order,
    OrderActivity, Permission, RolePermission, Shipment, User,
)
from .subscriptions.service import effective_subscription_status, subscription_time_remaining


SCAN_INTERVAL = timedelta(minutes=15)
LOW_STOCK_SUMMARY_THRESHOLD = 10
TRIAL_THRESHOLDS = (7, 3, 1, 0)
DELAYED_ORDER_STATUSES = ("new", "confirmed", "preparing", "ready")
DELAYED_SHIPMENT_STATUSES = ("handed_to_courier", "in_transit")

# category -> label and the permission a recipient must hold (None = any member)
CATEGORIES = {
    "low_stock": {"label": "Stok i ulët", "permission": "view_products"},
    "order_delay": {"label": "Porosi të vonuara", "permission": "view_orders"},
    "shipment_delay": {"label": "Dërgesa të vonuara", "permission": "view_shipments"},
    "cod_outstanding": {"label": "Shuma COD të pashlyera", "permission": "view_settlements"},
    "subscription": {"label": "Abonimi dhe periudha e provës", "permission": "manage_subscription"},
    "support": {"label": "Kërkesat për mbështetje", "permission": None},
}
SEVERITIES = ("info", "warning", "danger", "success")


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_business_settings(business):
    """Return the business settings row, creating it with defaults when missing
    (same lazy pattern as the settings page; e.g. seed-created businesses)."""
    settings = db.session.get(BusinessSettings, business.id)
    if settings is None:
        settings = BusinessSettings(business_id=business.id, timezone="Europe/Tirane")
        db.session.add(settings)
        db.session.flush()
    return settings


def safe_link(path):
    """Only internal, root-relative paths are allowed as notification links."""
    if not path or not isinstance(path, str):
        return None
    if not path.startswith("/") or path.startswith("//") or path.startswith("/\\"):
        return None
    return path


# --- permissions -----------------------------------------------------------

def allowed_permission_keys(membership, keys):
    """Return the subset of permission keys the membership holds (3 queries)."""
    keys = {key for key in keys if key}
    if membership is None or not keys:
        return set()
    permissions = {p.id: p.key for p in Permission.query.filter(Permission.key.in_(keys)).all()}
    if not permissions:
        return set()
    granted = {
        permissions[row.permission_id]
        for row in RolePermission.query.filter(
            RolePermission.role_id == membership.role_id,
            RolePermission.permission_id.in_(permissions.keys()),
        ).all()
    }
    for override in MembershipPermission.query.filter(
        MembershipPermission.membership_id == membership.id,
        MembershipPermission.permission_id.in_(permissions.keys()),
    ).all():
        key = permissions[override.permission_id]
        if override.granted:
            granted.add(key)
        else:
            granted.discard(key)
    return granted


def _category_permissions():
    return {meta["permission"] for meta in CATEGORIES.values() if meta["permission"]}


def visible_categories(membership):
    allowed = allowed_permission_keys(membership, _category_permissions())
    return [
        key for key, meta in CATEGORIES.items()
        if meta["permission"] is None or meta["permission"] in allowed
    ]


def _visible_query(membership):
    allowed = allowed_permission_keys(membership, _category_permissions())
    query = Notification.query.filter(
        Notification.business_id == membership.business_id,
        Notification.user_id == membership.user_id,
    )
    return query.filter(or_(
        Notification.required_permission.is_(None),
        Notification.required_permission.in_(allowed) if allowed else false(),
    ))


def visible_for(membership, unread_only=False):
    query = _visible_query(membership)
    if unread_only:
        query = query.filter(Notification.read_at.is_(None))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc())


def unread_count(membership):
    if membership is None:
        return 0
    return _visible_query(membership).filter(Notification.read_at.is_(None)).count()


def mark_read(membership, notification_id, now=None):
    notification = _visible_query(membership).filter(Notification.id == notification_id).first()
    if notification is None:
        return None
    if notification.read_at is None:
        notification.read_at = now or utc_now()
    return notification


def mark_all_read(membership, now=None):
    now = now or utc_now()
    ids = [row.id for row in _visible_query(membership).filter(Notification.read_at.is_(None)).all()]
    if ids:
        Notification.query.filter(Notification.id.in_(ids)).update(
            {Notification.read_at: now}, synchronize_session=False
        )
    return len(ids)


# --- preferences -----------------------------------------------------------

def preferences_for(business_id, user_id):
    stored = {
        pref.category: pref
        for pref in NotificationPreference.query.filter_by(business_id=business_id, user_id=user_id).all()
    }
    result = {}
    for category in CATEGORIES:
        pref = stored.get(category)
        result[category] = {
            "in_app": pref.in_app_enabled if pref else True,
            "email": pref.email_enabled if pref else False,
        }
    return result


def save_preferences(business_id, user_id, values, categories):
    """values: {category: {"in_app": bool, "email": bool}} limited to `categories`."""
    for category in categories:
        if category not in CATEGORIES:
            continue
        chosen = values.get(category, {})
        pref = NotificationPreference.query.filter_by(
            business_id=business_id, user_id=user_id, category=category
        ).first()
        if pref is None:
            pref = NotificationPreference(business_id=business_id, user_id=user_id, category=category)
            db.session.add(pref)
        pref.in_app_enabled = bool(chosen.get("in_app"))
        pref.email_enabled = bool(chosen.get("email"))


# --- delivery ----------------------------------------------------------------

def _recipients(business_id, permission_key, user_ids=None):
    query = BusinessMembership.query.join(User, User.id == BusinessMembership.user_id).filter(
        BusinessMembership.business_id == business_id,
        BusinessMembership.active.is_(True),
        User.active.is_(True),
    )
    if user_ids is not None:
        query = query.filter(BusinessMembership.user_id.in_(user_ids))
    memberships = query.all()
    if permission_key is None:
        return memberships
    return [m for m in memberships if permission_key in allowed_permission_keys(m, {permission_key})]


def notify(business_id, category, dedupe_key, title, body="", link_path=None,
           severity="info", user_ids=None, now=None):
    """Create one notification per eligible recipient; returns those created."""
    meta = CATEGORIES[category]
    if severity not in SEVERITIES:
        severity = "info"
    now = now or utc_now()
    link_path = safe_link(link_path)
    created = []
    recipients = _recipients(business_id, meta["permission"], user_ids=user_ids)
    if not recipients:
        return created
    existing = {
        row.user_id for row in Notification.query.filter(
            Notification.business_id == business_id,
            Notification.dedupe_key == dedupe_key,
        ).all()
    }
    for membership in recipients:
        if membership.user_id in existing:
            continue
        prefs = preferences_for(business_id, membership.user_id)[category]
        if not prefs["in_app"]:
            continue
        notification = Notification(
            business_id=business_id,
            user_id=membership.user_id,
            category=category,
            severity=severity,
            title=title[:200],
            body=(body or "")[:1000],
            link_path=link_path,
            required_permission=meta["permission"],
            dedupe_key=dedupe_key[:160],
            created_at=now,
        )
        savepoint = db.session.begin_nested()
        try:
            db.session.add(notification)
            db.session.flush()
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            continue
        created.append(notification)
        if prefs["email"]:
            queue_notification_email(notification, membership.user, now=now)
    return created


def queue_notification_email(notification, user, now=None):
    """Record a notification email. It is only transmitted when
    NOTIFICATION_EMAILS_ENABLED is true and SMTP is configured; otherwise it is
    kept as a development preview (APP_ENV=development) or marked suppressed."""
    from .email_service import EmailService

    now = now or utc_now()
    base_url = current_app.config.get("APP_BASE_URL", "").rstrip("/")
    link = f"{base_url}{notification.link_path}" if base_url and notification.link_path else None
    context = {"notification": notification, "user": user, "link": link}
    subject = f"PostaFlow: {notification.title}"[:255]
    text_body = render_template("emails/notification.txt", **context)
    html_body = render_template("emails/notification.html", **context)
    entry = EmailOutbox(
        business_id=notification.business_id,
        user_id=user.id,
        notification_id=notification.id,
        to_email=user.email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        created_at=now,
    )
    config = current_app.config
    if config.get("NOTIFICATION_EMAILS_ENABLED") and config.get("SMTP_HOST") and config.get("SMTP_FROM"):
        EmailService().send(user.email, subject, text_body, html_body)
        entry.status = "sent"
        entry.sent_at = now
    elif config.get("APP_ENV") == "development":
        entry.status = "preview"
    else:
        entry.status = "suppressed"
    db.session.add(entry)
    return entry


# --- generators --------------------------------------------------------------

def _generate_low_stock(business, now):
    items = low_stock_items(business.id)
    if not items:
        return 0
    year, week, _ = now.isocalendar()
    period = f"{year}-W{week:02d}"
    inventory_link = url_for("products.inventory", stock_status="low")
    if len(items) > LOW_STOCK_SUMMARY_THRESHOLD:
        return len(notify(
            business.id, "low_stock", f"low_stock:summary:{period}",
            f"{len(items)} artikuj me stok të ulët",
            "Disa produkte ose variante kanë stok të disponueshëm në ose nën minimumin e caktuar.",
            inventory_link, "warning", now=now,
        ))
    created = 0
    for item in items:
        product, variant = item["product"], item["variant"]
        name = product.name
        if variant is not None:
            name = f"{product.name} ({variant.sku or 'variant #' + str(variant.id)})"
        created += len(notify(
            business.id, "low_stock",
            f"low_stock:{product.id}:{variant.id if variant else 0}:{period}",
            f"Stok i ulët: {name}",
            f"Stoku i disponueshëm është {item['available']} (minimumi: {item['minimum']}).",
            url_for("products.detail", product_id=product.id),
            "danger" if item["available"] <= 0 else "warning", now=now,
        ))
    return created


def _generate_order_delays(business, now):
    days = int(current_app.config.get("ORDER_DELAY_DAYS", 2))
    cutoff = now - timedelta(days=days)
    last_change = db.session.query(
        OrderActivity.order_id, func.max(OrderActivity.created_at).label("changed_at")
    ).filter(
        OrderActivity.business_id == business.id,
        OrderActivity.event_type.in_(("created", "status_changed")),
    ).group_by(OrderActivity.order_id).subquery()
    rows = db.session.query(Order, last_change.c.changed_at).outerjoin(
        last_change, last_change.c.order_id == Order.id
    ).filter(
        Order.business_id == business.id,
        Order.archived.is_(False),
        Order.status.in_(DELAYED_ORDER_STATUSES),
    ).all()
    created = 0
    for order, changed_at in rows:
        reference = changed_at or order.created_at
        if reference is None or reference > cutoff:
            continue
        created += len(notify(
            business.id, "order_delay", f"order_delay:{order.id}:{order.status}",
            f"Porosia {order.order_number} është e vonuar",
            f"Porosia ka më shumë se {days} ditë pa ndryshim statusi.",
            url_for("orders.detail", order_id=order.id), "warning", now=now,
        ))
    return created


def _generate_shipment_delays(business, now):
    days = int(current_app.config.get("SHIPMENT_DELAY_DAYS", 5))
    cutoff = now - timedelta(days=days)
    shipments = Shipment.query.filter(
        Shipment.business_id == business.id,
        Shipment.status.in_(DELAYED_SHIPMENT_STATUSES),
        func.coalesce(Shipment.shipped_at, Shipment.created_at) <= cutoff,
    ).all()
    created = 0
    for shipment in shipments:
        created += len(notify(
            business.id, "shipment_delay", f"shipment_delay:{shipment.id}:{shipment.status}",
            f"Dërgesa {shipment.tracking_number} është e vonuar",
            f"Dërgesa është në korrier për më shumë se {days} ditë pa u dorëzuar.",
            url_for("shipments.index"), "warning", now=now,
        ))
    return created


def _generate_cod_outstanding(business, now):
    # Same criterion as ReportingService.outstanding_cod_settlements: positive discrepancy only.
    settlements = CourierSettlement.query.filter(
        CourierSettlement.business_id == business.id,
        CourierSettlement.discrepancy_amount > 0,
    ).all()
    created = 0
    for settlement in settlements:
        amount = Decimal(settlement.discrepancy_amount).quantize(Decimal("0.01"))
        created += len(notify(
            business.id, "cod_outstanding", f"cod:{settlement.id}:{amount}",
            f"Shumë COD e pashlyer: {settlement.settlement_number}",
            f"Diferenca e pashlyer nga korrieri është {amount} {business.currency}.",
            url_for("reconciliation.detail", settlement_id=settlement.id), "warning", now=now,
        ))
    return created


def _generate_subscription(business, now):
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    if subscription is None or subscription.status not in ("trialing", "active", "expired"):
        return 0
    link = url_for("subscriptions.index")
    if effective_subscription_status(subscription, now=now) == "expired":
        ends = subscription.trial_ends_at or subscription.current_period_end
        return len(notify(
            business.id, "subscription",
            f"subscription_expired:{subscription.id}:{ends.date() if ends else 'none'}",
            "Abonimi ka skaduar",
            "Të dhënat ruhen dhe mund të shikohen, por krijimi i të dhënave të reja është i bllokuar deri në rinovim.",
            link, "danger", now=now,
        ))
    remaining = subscription_time_remaining(subscription, now=now)
    if remaining is None or remaining["days"] > TRIAL_THRESHOLDS[0]:
        return 0
    threshold = min(t for t in TRIAL_THRESHOLDS if remaining["days"] <= t)
    label = "Periudha e provës" if remaining["kind"] == "trial" else "Periudha e abonimit"
    days_text = "skadon sot" if remaining["days"] == 0 else f"skadon pas {remaining['days']} ditësh"
    return len(notify(
        business.id, "subscription",
        f"subscription:{subscription.id}:{remaining['kind']}:{remaining['ends_at'].date()}:{threshold}",
        f"{label} {days_text}",
        "Rinovoni abonimin për të vazhduar krijimin e porosive dhe të dhënave të reja.",
        link, "danger" if threshold <= 1 else "warning", now=now,
    ))


GENERATORS = (
    _generate_low_stock,
    _generate_order_delays,
    _generate_shipment_delays,
    _generate_cod_outstanding,
    _generate_subscription,
)


def scan_business(business, now=None):
    """Run every generator for one business. Requires a request context (url_for)."""
    now = now or utc_now()
    if not business.active:
        return 0
    created = sum(generator(business, now) for generator in GENERATORS)
    ensure_business_settings(business).notifications_scanned_at = now
    return created


def maybe_scan(business, now=None):
    """Throttled scan used on page loads. Never raises into the caller."""
    now = now or utc_now()
    settings = db.session.get(BusinessSettings, business.id)
    if settings is not None and settings.notifications_scanned_at and (
        now - settings.notifications_scanned_at < SCAN_INTERVAL
    ):
        return 0
    try:
        created = scan_business(business, now=now)
        db.session.commit()
        return created
    except Exception:  # an alert scan must never break the page being viewed
        db.session.rollback()
        current_app.logger.exception("Notification scan failed for business %s", business.id)
        return 0


def generate_all(now=None):
    now = now or utc_now()
    total = 0
    for business in Business.query.filter_by(active=True).order_by(Business.id).all():
        total += scan_business(business, now=now)
        db.session.commit()
    return total
