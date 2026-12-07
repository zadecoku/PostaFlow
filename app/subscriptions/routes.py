from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import (
    BusinessSubscription, SubscriptionHistory, SubscriptionPayment, SubscriptionPlan,
)
from ..subscriptions.service import (
    effective_subscription_status, refresh_subscription_state, subscription_usage_summary,
    subscription_time_remaining, usage_limit,
)
from ..tenant import current_business, require_permission


from ..security import rate_limited

subscriptions_bp = Blueprint("subscriptions", __name__, url_prefix="/subscription")


@subscriptions_bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    business = current_business()
    require_permission("view_dashboard", allow_expired=True)
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    if subscription is None:
        abort(404)
    if refresh_subscription_state(subscription):
        db.session.commit()

    if request.method == "POST":
        require_permission("manage_subscription", allow_expired=True)
        if rate_limited("payment-request", 5, 3600, identity=f"business:{business.id}"):
            flash("Shumë kërkesa pagese brenda një ore. Provoni përsëri më vonë.", "error")
            return redirect(url_for("subscriptions.index"))
        plan = SubscriptionPlan.query.filter_by(
            key=request.form.get("plan_key", "").strip(),
            active=True,
        ).first()
        reference = request.form.get("reference", "").strip()
        note = request.form.get("note", "").strip() or None
        if plan is None or plan.key == "legacy":
            abort(400)
        if not reference or len(reference) > 120 or (note and len(note) > 500):
            flash("Vendosni një referencë të vlefshme për pagesën manuale.", "error")
            return redirect(url_for("subscriptions.index"))

        payment = SubscriptionPayment(
            business_id=business.id,
            subscription_id=subscription.id,
            plan_id=plan.id,
            amount=Decimal(plan.monthly_price),
            currency=plan.currency,
            status="pending",
            reference=reference,
            note=note,
            created_by=current_user.id,
        )
        try:
            db.session.add(payment)
            db.session.flush()
            db.session.add(SubscriptionHistory(
                business_id=business.id,
                subscription_id=subscription.id,
                actor_user_id=current_user.id,
                action="manual_payment_submitted",
                details=f"payment_id={payment.id};plan={plan.key};amount={payment.amount}",
            ))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409)
        flash("Kërkesa për pagesë u regjistrua për verifikim manual.", "success")
        return redirect(url_for("subscriptions.index"))

    payments = SubscriptionPayment.query.filter_by(
        business_id=business.id,
    ).order_by(SubscriptionPayment.created_at.desc()).all()
    history = SubscriptionHistory.query.filter_by(
        business_id=business.id,
    ).order_by(SubscriptionHistory.created_at.desc()).limit(30).all()
    plans = SubscriptionPlan.query.filter_by(active=True).filter(
        SubscriptionPlan.key != "legacy"
    ).order_by(SubscriptionPlan.monthly_price).all()
    usage = subscription_usage_summary(subscription, business.id)
    usage_items = []
    definitions = (
        ("orders", "orders_month", "Porositë mujore"),
        ("active_products", "active_products", "Produkte aktive"),
        ("team_members", "users", "Anëtarë të ekipit"),
    )
    for usage_key, limit_key, label in definitions:
        current = usage[usage_key]
        limit = usage_limit(subscription, limit_key)
        remaining = None if limit is None else max(limit - current, 0)
        percent = 0 if limit is None or limit == 0 else min(round(current * 100 / limit), 100)
        warning = None
        if limit is not None:
            if percent >= 100:
                warning = "Kufiri është arritur plotësisht. Krijimi i resurseve të reja është i bllokuar."
            elif percent >= 90:
                warning = "Keni përdorur 90% ose më shumë të kufirit të planit."
            elif percent >= 80:
                warning = "Keni përdorur 80% të kufirit të planit."
        usage_items.append({
            "label": label,
            "current": current,
            "limit": limit,
            "remaining": remaining,
            "percent": percent,
            "warning": warning,
        })
    remaining = subscription_time_remaining(subscription)
    remaining_trial_days = remaining["days"] if remaining and remaining["kind"] == "trial" else None
    return render_template(
        "subscriptions/index.html",
        subscription=subscription,
        subscription_status=effective_subscription_status(subscription),
        plans=plans,
        payments=payments,
        history=history,
        usage=usage,
        usage_items=usage_items,
        remaining_trial_days=remaining_trial_days,
    )
