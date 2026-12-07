import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import update

from ..extensions import db
from ..models import (
    Business, BusinessSubscription, PlatformAuditLog, SubscriptionHistory,
    SubscriptionPayment, SubscriptionPlan, User,
)
from ..subscriptions.service import (
    add_subscription_history, effective_subscription_status,
    start_or_extend_paid_period, utc_now,
)
from ..tenant import platform_admin_required


platform_admin_bp = Blueprint("platform_admin", __name__, url_prefix="/platform-admin")
MANAGEABLE_PLAN_KEYS = {"starter", "professional", "business"}
PLAN_FEATURES = {
    "core": "Menaxhimi bazë",
    "shipping": "Dërgesat dhe korrierët",
    "returns": "Kthimet",
    "reconciliation": "Rakordimi i pagesave",
    "expenses": "Shpenzimet",
    "financial_analytics": "Analitika financiare",
    "reports": "Raportet",
    "team_management": "Menaxhimi i ekipit",
}


def _record_platform_action(action, object_type, object_id, details=None):
    db.session.add(PlatformAuditLog(
        actor_user_id=current_user.id,
        action=action,
        object_type=object_type,
        object_id=str(object_id),
        details=details,
    ))


def _is_ascii_integer(value):
    return bool(value) and value.isascii() and value.isdecimal()


def _platform_businesses_query():
    return Business.query.order_by(Business.created_at.desc(), Business.id.desc())


@platform_admin_bp.route("/")
@platform_admin_required
def dashboard():
    now = utc_now()
    active_subscriptions = BusinessSubscription.query.join(Business).filter(
        Business.active.is_(True),
        BusinessSubscription.status == "active",
        BusinessSubscription.current_period_start <= now,
        BusinessSubscription.current_period_end > now,
    ).all()
    monthly_recurring_revenue = sum(
        (subscription.plan.monthly_price for subscription in active_subscriptions),
        Decimal("0.00"),
    )
    return render_template(
        "platform_admin/dashboard.html",
        platform_admin=current_user,
        business_count=Business.query.count(),
        active_business_count=Business.query.filter_by(active=True).count(),
        user_count=User.query.count(),
        active_subscription_count=len(active_subscriptions),
        monthly_recurring_revenue=monthly_recurring_revenue,
        pending_payments=SubscriptionPayment.query.filter_by(status="pending")
        .order_by(SubscriptionPayment.created_at.asc()).limit(100).all(),
    )


@platform_admin_bp.route("/businesses")
@platform_admin_required
def businesses():
    page = request.args.get("page", 1, type=int)
    pagination = _platform_businesses_query().paginate(
        page=max(page, 1),
        per_page=25,
        error_out=False,
    )
    subscription_statuses = {
        subscription.business_id: effective_subscription_status(subscription)
        for subscription in BusinessSubscription.query.filter(
            BusinessSubscription.business_id.in_(
                [business.id for business in pagination.items]
            )
        ).all()
    } if pagination.items else {}
    return render_template(
        "platform_admin/businesses.html",
        platform_admin=current_user,
        businesses=pagination,
        subscription_statuses=subscription_statuses,
    )


@platform_admin_bp.route("/businesses/<int:business_id>/status", methods=["POST"])
@platform_admin_required
def set_business_status(business_id):
    business = db.session.get(Business, business_id)
    if business is None:
        abort(404)
    status = request.form.get("status", "")
    if status not in {"active", "suspended"}:
        abort(400)
    is_active = status == "active"
    if business.active == is_active:
        abort(409)
    business.active = is_active
    _record_platform_action(
        "business_reactivated" if is_active else "business_suspended",
        "business",
        business.id,
    )
    db.session.commit()
    flash(
        "Llogaria e biznesit u riaktivizua." if is_active else "Llogaria e biznesit u pezullua.",
        "success",
    )
    return redirect(url_for("platform_admin.businesses"))


@platform_admin_bp.route("/businesses/<int:business_id>/extend-trial", methods=["POST"])
@platform_admin_required
def extend_trial(business_id):
    subscription = BusinessSubscription.query.filter_by(business_id=business_id).first()
    if subscription is None:
        abort(404)
    if subscription.plan.key != "trial" or subscription.status not in {"trialing", "expired"}:
        abort(409)
    days_text = request.form.get("days", "")
    if not _is_ascii_integer(days_text) or not 1 <= int(days_text) <= 90:
        abort(400)
    days = int(days_text)
    now = utc_now()
    base = subscription.trial_ends_at
    if base is None or base < now:
        base = now
    subscription.status = "trialing"
    subscription.trial_started_at = subscription.trial_started_at or now
    subscription.trial_ends_at = base + timedelta(days=days)
    subscription.updated_at = now
    add_subscription_history(
        subscription,
        "trial_extended",
        actor_user_id=current_user.id,
        details=f"days={days};new_end={subscription.trial_ends_at.isoformat()}",
    )
    _record_platform_action(
        "trial_extended",
        "business_subscription",
        subscription.id,
        details=f"business_id={business_id};days={days}",
    )
    db.session.commit()
    flash(f"Periudha e provës u zgjat me {days} ditë.", "success")
    return redirect(url_for("platform_admin.businesses"))


@platform_admin_bp.route("/plans", methods=["GET", "POST"])
@platform_admin_required
def plans():
    if request.method == "POST":
        plan_id = request.form.get("plan_id", type=int)
        plan = db.session.get(SubscriptionPlan, plan_id) if plan_id else None
        if plan is None or plan.key not in MANAGEABLE_PLAN_KEYS:
            abort(404)
        name = request.form.get("name", "").strip()
        price_text = request.form.get("monthly_price", "").strip()
        feature_keys = set(request.form.getlist("features"))
        user_limit = request.form.get("users", "").strip()
        orders_limit = request.form.get("orders_month", "").strip()
        products_limit = request.form.get("active_products", "").strip()
        if not name or len(name) > 80 or not feature_keys.issubset(PLAN_FEATURES):
            abort(400)
        if "core" not in feature_keys:
            abort(400)
        try:
            price = Decimal(price_text)
        except (InvalidOperation, ValueError):
            abort(400)
        if not price.is_finite() or price <= 0 or price > Decimal("99999999.99"):
            abort(400)
        price = price.quantize(Decimal("0.01"))
        if user_limit and (
            not _is_ascii_integer(user_limit)
            or not 1 <= int(user_limit) <= 10000
        ):
            abort(400)
        for limit_value in (orders_limit, products_limit):
            if limit_value and (
                not _is_ascii_integer(limit_value)
                or not 1 <= int(limit_value) <= 100000
            ):
                abort(400)
        if price != plan.monthly_price and SubscriptionPayment.query.filter_by(
            plan_id=plan.id,
            status="pending",
        ).first():
            abort(409)

        previous_values = (
            f"name={plan.name};price={plan.monthly_price};active={str(plan.active).lower()};"
            f"features={plan.features_json};limits={plan.usage_limits_json}"
        )
        plan.name = name
        plan.monthly_price = price
        plan.currency = "ALL"
        plan.features_json = json.dumps(sorted(feature_keys), separators=(",", ":"))
        plan.usage_limits_json = json.dumps(
            {
                "users": int(user_limit) if user_limit else None,
                "orders_month": int(orders_limit) if orders_limit else None,
                "active_products": int(products_limit) if products_limit else None,
            },
            separators=(",", ":"),
        )
        plan.active = request.form.get("active") == "on"
        _record_platform_action(
            "subscription_plan_updated",
            "subscription_plan",
            plan.id,
            details=(
                f"key={plan.key};old=[{previous_values}];"
                f"new=[name={name};price={price};active={str(plan.active).lower()}];"
                f"features={','.join(sorted(feature_keys))};users={user_limit or 'unlimited'}"
            ),
        )
        db.session.commit()
        flash("Plani i abonimit u ruajt.", "success")
        return redirect(url_for("platform_admin.plans"))

    all_plans = SubscriptionPlan.query.order_by(SubscriptionPlan.monthly_price).all()
    return render_template(
        "platform_admin/plans.html",
        platform_admin=current_user,
        plans=all_plans,
        plan_features_by_id={
            plan.id: set(json.loads(plan.features_json))
            for plan in all_plans
        },
        plan_limits_by_id={
            plan.id: json.loads(plan.usage_limits_json)
            for plan in all_plans
        },
        manageable_plan_keys=MANAGEABLE_PLAN_KEYS,
        plan_features=PLAN_FEATURES,
    )


@platform_admin_bp.route("/audit")
@platform_admin_required
def audit_log():
    page = request.args.get("page", 1, type=int)
    audit_logs = PlatformAuditLog.query.order_by(
        PlatformAuditLog.created_at.desc(),
        PlatformAuditLog.id.desc(),
    ).paginate(page=max(page, 1), per_page=50, error_out=False)
    return render_template(
        "platform_admin/audit.html",
        platform_admin=current_user,
        audit_logs=audit_logs,
    )


@platform_admin_bp.route("/subscriptions/payments/<int:payment_id>/confirm", methods=["POST"])
@platform_admin_required
def confirm_subscription_payment(payment_id):
    payment = db.session.get(SubscriptionPayment, payment_id)
    if payment is None:
        abort(404)
    if payment.status != "pending":
        abort(409)

    subscription = db.session.get(BusinessSubscription, payment.subscription_id)
    plan = db.session.get(SubscriptionPlan, payment.plan_id)
    if (
        subscription is None
        or plan is None
        or subscription.business_id != payment.business_id
        or payment.amount <= 0
        or payment.amount != plan.monthly_price
        or payment.currency != plan.currency
    ):
        abort(400)

    now = utc_now()
    result = db.session.execute(
        update(SubscriptionPayment)
        .where(
            SubscriptionPayment.id == payment.id,
            SubscriptionPayment.status == "pending",
        )
        .values(status="confirmed", confirmed_by=current_user.id, confirmed_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        abort(409)

    start_or_extend_paid_period(subscription, plan, now=now)
    db.session.add(SubscriptionHistory(
        business_id=payment.business_id,
        subscription_id=subscription.id,
        actor_user_id=current_user.id,
        action="manual_payment_confirmed",
        details=f"payment_id={payment.id};plan={plan.key};amount={payment.amount}",
    ))
    _record_platform_action(
        "manual_payment_confirmed",
        "subscription_payment",
        payment.id,
        details=f"business_id={payment.business_id};plan={plan.key};amount={payment.amount}",
    )
    db.session.commit()
    flash("Pagesa u konfirmua dhe abonimi u aktivizua.", "success")
    return redirect(url_for("platform_admin.dashboard"))


@platform_admin_bp.route("/subscriptions/payments/<int:payment_id>/reject", methods=["POST"])
@platform_admin_required
def reject_subscription_payment(payment_id):
    payment = db.session.get(SubscriptionPayment, payment_id)
    if payment is None:
        abort(404)
    if payment.status != "pending":
        abort(409)

    now = utc_now()
    result = db.session.execute(
        update(SubscriptionPayment)
        .where(
            SubscriptionPayment.id == payment.id,
            SubscriptionPayment.status == "pending",
        )
        .values(status="rejected", confirmed_by=current_user.id, confirmed_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        abort(409)
    db.session.add(SubscriptionHistory(
        business_id=payment.business_id,
        subscription_id=payment.subscription_id,
        actor_user_id=current_user.id,
        action="manual_payment_rejected",
        details=f"payment_id={payment.id}",
    ))
    _record_platform_action(
        "manual_payment_rejected",
        "subscription_payment",
        payment.id,
        details=f"business_id={payment.business_id}",
    )
    db.session.commit()
    flash("Kërkesa për pagesë u refuzua.", "success")
    return redirect(url_for("platform_admin.dashboard"))


# --- Phase 6.4: support ticket management -------------------------------------

@platform_admin_bp.route("/support")
@platform_admin_required
def support_tickets():
    from ..models import SupportTicket
    from ..support_service import CATEGORIES, PRIORITIES, STATUSES

    status = request.args.get("status", "")
    query = SupportTicket.query
    if status in STATUSES:
        query = query.filter(SupportTicket.status == status)
    else:
        status = ""
    tickets = query.order_by(SupportTicket.last_activity_at.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=30, error_out=False
    )
    return render_template(
        "platform_admin/support_index.html", tickets=tickets, status=status,
        statuses=STATUSES, categories=CATEGORIES, priorities=PRIORITIES,
    )


@platform_admin_bp.route("/support/<int:ticket_id>")
@platform_admin_required
def support_ticket(ticket_id):
    from ..models import SupportTicket
    from ..support_service import CATEGORIES, PRIORITIES, STATUSES

    ticket = db.session.get(SupportTicket, ticket_id) or abort(404)
    return render_template(
        "platform_admin/support_detail.html", ticket=ticket,
        statuses=STATUSES, categories=CATEGORIES, priorities=PRIORITIES,
    )


@platform_admin_bp.route("/support/<int:ticket_id>/reply", methods=["POST"])
@platform_admin_required
def support_reply(ticket_id):
    from ..models import SupportTicket, SupportTicketMessage
    from ..notification_service import notify
    from ..support_service import BODY_MAX, clean_text, validate_body

    ticket = db.session.get(SupportTicket, ticket_id) or abort(404)
    body = clean_text(request.form.get("body"), BODY_MAX)
    internal = request.form.get("internal") == "on"
    errors = validate_body(body)
    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("platform_admin.support_ticket", ticket_id=ticket.id))
    now = utc_now()
    message = SupportTicketMessage(
        ticket_id=ticket.id, business_id=ticket.business_id, author_id=current_user.id,
        is_platform_admin=True, is_internal=internal, body=body, created_at=now,
    )
    db.session.add(message)
    db.session.flush()
    if not internal:
        if ticket.status in ("open", "in_progress"):
            ticket.status = "awaiting_customer"
        ticket.last_activity_at = now
        notify(
            ticket.business_id, "support", f"support_reply:{message.id}",
            f"Përgjigje e re për kërkesën #{ticket.id}",
            ticket.subject, url_for("support.detail", ticket_id=ticket.id),
            "info", user_ids=[ticket.created_by_id], now=now,
        )
    ticket.updated_at = now
    _record_platform_action(
        "support_internal_note" if internal else "support_reply", "support_ticket", ticket.id,
        details=f"business_id={ticket.business_id};message_id={message.id}",
    )
    db.session.commit()
    flash("Shënimi i brendshëm u ruajt." if internal else "Përgjigja u dërgua.", "success")
    return redirect(url_for("platform_admin.support_ticket", ticket_id=ticket.id))


@platform_admin_bp.route("/support/<int:ticket_id>/update", methods=["POST"])
@platform_admin_required
def support_update(ticket_id):
    from ..models import SupportTicket
    from ..support_service import PRIORITIES, STATUSES

    ticket = db.session.get(SupportTicket, ticket_id) or abort(404)
    status = request.form.get("status", ticket.status)
    priority = request.form.get("priority", ticket.priority)
    if status not in STATUSES or priority not in PRIORITIES:
        abort(400)
    changes = []
    if status != ticket.status:
        changes.append(f"status:{ticket.status}->{status}")
        ticket.status = status
        ticket.closed_at = utc_now() if status == "closed" else None
    if priority != ticket.priority:
        changes.append(f"priority:{ticket.priority}->{priority}")
        ticket.priority = priority
    assign = request.form.get("assign")
    if assign == "me" and ticket.assigned_admin_id != current_user.id:
        changes.append(f"assigned:{ticket.assigned_admin_id}->{current_user.id}")
        ticket.assigned_admin_id = current_user.id
    elif assign == "none" and ticket.assigned_admin_id is not None:
        changes.append(f"assigned:{ticket.assigned_admin_id}->none")
        ticket.assigned_admin_id = None
    if changes:
        ticket.updated_at = utc_now()
        _record_platform_action(
            "support_ticket_updated", "support_ticket", ticket.id,
            details=f"business_id={ticket.business_id};" + ";".join(changes),
        )
        db.session.commit()
        flash("Kërkesa u përditësua.", "success")
    return redirect(url_for("platform_admin.support_ticket", ticket_id=ticket.id))


@platform_admin_bp.route("/data-requests")
@platform_admin_required
def data_requests():
    from ..models import DataRequest
    from ..privacy.routes import REQUEST_STATUSES, REQUEST_TYPES

    status = request.args.get("status", "")
    query = DataRequest.query
    if status in REQUEST_STATUSES:
        query = query.filter(DataRequest.status == status)
    else:
        status = ""
    items = query.order_by(DataRequest.created_at.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=30, error_out=False
    )
    return render_template(
        "platform_admin/data_requests.html", items=items, status=status,
        statuses=REQUEST_STATUSES, types=REQUEST_TYPES,
    )


@platform_admin_bp.route("/data-requests/<int:request_id>/update", methods=["POST"])
@platform_admin_required
def update_data_request(request_id):
    """Record the handling of a privacy request. Never deletes data.

    Account closure is fulfilled by deactivating the account (reversible) and
    ending its sessions; deletion requests can only be marked as handled.
    """
    from ..models import DataRequest, User
    from ..privacy.routes import REQUEST_STATUSES
    from ..security import bump_session_version

    item = db.session.get(DataRequest, request_id) or abort(404)
    new_status = request.form.get("status", item.status)
    note = (request.form.get("resolution_note", "") or "").strip()
    action = request.form.get("account_action", "")
    if new_status not in REQUEST_STATUSES or len(note) > 2000:
        flash("Të dhënat e përditësimit janë të pavlefshme.", "error")
        return redirect(url_for("platform_admin.data_requests"))
    if new_status in {"completed", "rejected"} and not note:
        flash("Shkruani një shënim përgjigjeje para mbylljes së kërkesës.", "error")
        return redirect(url_for("platform_admin.data_requests"))
    subject = db.session.get(User, item.user_id)
    details = [f"status={item.status}->{new_status}"]
    if action in {"deactivate", "reactivate"}:
        if item.request_type != "account_closure" or subject is None:
            abort(400)
        if subject.id == current_user.id or subject.platform_admin:
            flash("Llogaritë e administratorëve nuk mbyllen nga ky panel.", "error")
            return redirect(url_for("platform_admin.data_requests"))
        subject.active = action == "reactivate"
        if action == "deactivate":
            bump_session_version(subject)
        details.append(f"account={'active' if subject.active else 'inactive'}")
    item.status = new_status
    item.resolution_note = note or item.resolution_note
    if new_status in {"completed", "rejected"}:
        item.handled_at = datetime.now(timezone.utc).replace(tzinfo=None)
        item.handled_by_id = current_user.id
    _record_platform_action(
        "data_request_updated", "data_request", item.id,
        f"type={item.request_type}; " + "; ".join(details),
    )
    db.session.commit()
    flash("Kërkesa u përditësua.", "success")
    return redirect(url_for("platform_admin.data_requests"))
