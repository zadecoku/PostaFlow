import json
from calendar import monthrange
from datetime import datetime, timedelta, timezone

from ..extensions import db
from ..models import (
    BusinessMembership, BusinessSubscription, Order, Product, SubscriptionHistory,
    SubscriptionPlan, TeamInvitation,
)
from sqlalchemy import func
from werkzeug.exceptions import HTTPException


TRIAL_LENGTH_DAYS = 14
FINANCIAL_PERMISSIONS = {"view_financial_reports"}


class SubscriptionQuotaError(HTTPException):
    code = 402
    description = "Është arritur kufiri i planit aktual të abonimit."


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def plan_features(plan):
    features = json.loads(plan.features_json)
    if not isinstance(features, list) or not all(isinstance(item, str) for item in features):
        raise ValueError("Subscription plan features must be a JSON string array.")
    return set(features)


def plan_usage_limits(plan):
    limits = json.loads(plan.usage_limits_json)
    if not isinstance(limits, dict):
        raise ValueError("Subscription plan usage limits must be a JSON object.")
    return limits


def effective_subscription_status(subscription, now=None):
    now = now or utc_now()
    if subscription.status == "trialing" and subscription.trial_ends_at and subscription.trial_ends_at <= now:
        return "expired"
    if subscription.status == "active" and subscription.current_period_end and subscription.current_period_end <= now:
        return "expired"
    if subscription.status in {"expired", "cancelled"}:
        return "expired"
    return subscription.status


def refresh_subscription_state(subscription, now=None):
    now = now or utc_now()
    status = effective_subscription_status(subscription, now=now)
    if status != "expired" or subscription.status == "expired":
        return False
    previous_status = subscription.status
    subscription.status = "expired"
    subscription.updated_at = now
    add_subscription_history(
        subscription,
        "trial_expired" if previous_status == "trialing" else "subscription_expired",
        details=f"previous_status={previous_status}",
    )
    return True


def permission_feature(permission_key):
    if permission_key in FINANCIAL_PERMISSIONS:
        return "financial_analytics"
    if permission_key == "view_sales_reports":
        return "reports"
    if permission_key == "manage_team":
        return "team_management"
    if permission_key in {
        "view_shipments", "manage_shipments", "view_couriers", "manage_couriers",
    }:
        return "shipping"
    if permission_key in {"view_returns", "manage_returns"}:
        return "returns"
    if permission_key in {"view_settlements", "manage_settlements"}:
        return "reconciliation"
    if permission_key in {"view_expenses", "manage_expenses"}:
        return "expenses"
    if permission_key == "export_business_data":
        return None
    return "core"


def subscription_allows(subscription, permission_key, allow_expired=False):
    if subscription is None:
        return False
    status = effective_subscription_status(subscription)
    if status == "expired" and not allow_expired:
        if not (permission_key.startswith("view_") or permission_key.startswith("export_")):
            return False
    feature = permission_feature(permission_key)
    if feature and feature not in plan_features(subscription.plan):
        return False
    return status in {"trialing", "active", "grandfathered"} or (
        status == "expired" and (allow_expired or permission_key.startswith(("view_", "export_")))
    )


def subscription_time_remaining(subscription, now=None):
    """Remaining time of the current trial or paid period, or None.

    Returns {"kind": "trial"|"period", "ends_at": datetime, "days": int}
    where days are whole days remaining (never negative).
    """
    if subscription is None:
        return None
    now = now or utc_now()
    if subscription.status == "trialing" and subscription.trial_ends_at:
        kind, ends_at = "trial", subscription.trial_ends_at
    elif subscription.status == "active" and subscription.current_period_end:
        kind, ends_at = "period", subscription.current_period_end
    else:
        return None
    return {"kind": kind, "ends_at": ends_at, "days": max(0, (ends_at - now).days)}


def usage_limit(subscription, limit_key):
    value = plan_usage_limits(subscription.plan).get(limit_key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Invalid subscription usage limit: {limit_key}")
    return value


def usage_limit_allows(subscription, limit_key, current_usage):
    limit = usage_limit(subscription, limit_key)
    return limit is None or current_usage < limit


def usage_period(subscription, now=None):
    now = now or utc_now()
    if subscription.status in {"active", "trialing"}:
        period_start = subscription.current_period_start
        period_end = subscription.current_period_end
        if subscription.status == "trialing":
            period_start = subscription.trial_started_at
            period_end = subscription.trial_ends_at
        if period_start and period_end:
            return period_start, period_end
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), (
        now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        + timedelta(days=32)
    ).replace(day=1)


def monthly_order_count(business_id, subscription, now=None):
    period_start, period_end = usage_period(subscription, now=now)
    return Order.query.filter(
        Order.business_id == business_id,
        Order.created_at >= period_start,
        Order.created_at < period_end,
    ).count()


def active_product_count(business_id):
    return Product.query.filter_by(business_id=business_id, active=True).count()


def team_usage_count(business_id, now=None):
    now = now or utc_now()
    active = BusinessMembership.query.filter_by(
        business_id=business_id,
        active=True,
    ).count()
    pending = TeamInvitation.query.filter(
        TeamInvitation.business_id == business_id,
        TeamInvitation.accepted_at.is_(None),
        TeamInvitation.revoked_at.is_(None),
        TeamInvitation.expires_at > now,
    ).count()
    return active + pending


def subscription_usage_summary(subscription, business_id, now=None):
    now = now or utc_now()
    period_start, period_end = usage_period(subscription, now=now)
    return {
        "period_start": period_start,
        "period_end": period_end,
        "orders": monthly_order_count(business_id, subscription, now=now),
        "active_products": active_product_count(business_id),
        "team_members": team_usage_count(business_id, now=now),
    }


def enforce_quota(subscription, business_id, resource_key, now=None, increment=1):
    if subscription is None:
        raise SubscriptionQuotaError(
            description="Abonimi nuk është i aktivuar. Verifikoni ose rinovoni abonimin."
        )
    status = effective_subscription_status(subscription, now=now)
    if status == "expired":
        raise SubscriptionQuotaError(
            description="Abonimi ka skaduar. Regjistrimi i resurseve të reja është i bllokuar deri në rinovim."
        )
    if status not in {"trialing", "active", "grandfathered"}:
        raise SubscriptionQuotaError(
            description="Abonimi nuk lejon krijimin e resurseve të reja."
        )
    if status == "grandfathered":
        return

    limit_key = {
        "order": "orders_month",
        "product": "active_products",
        "team": "users",
    }.get(resource_key)
    if not limit_key:
        raise ValueError("Unknown subscription quota resource.")

    locked_subscription = db.session.query(BusinessSubscription).filter(
        BusinessSubscription.id == subscription.id
    ).with_for_update().one()
    summary = subscription_usage_summary(locked_subscription, business_id, now=now)
    usage_key = {
        "orders_month": "orders",
        "active_products": "active_products",
        "users": "team_members",
    }[limit_key]
    current_usage = summary[usage_key]
    limit = usage_limit(locked_subscription, limit_key)
    if limit is not None and current_usage + increment > limit:
        names = {
            "orders_month": "porosive mujore",
            "active_products": "produkteve aktive",
            "users": "përdoruesve",
        }
        raise SubscriptionQuotaError(
            description=f"Është arritur kufiri i planit për {names[limit_key]}."
        )


def add_subscription_history(subscription, action, actor_user_id=None, details=None):
    db.session.add(SubscriptionHistory(
        business_id=subscription.business_id,
        subscription_id=subscription.id,
        actor_user_id=actor_user_id,
        action=action,
        details=details,
    ))


def create_trial_subscription(business_id, actor_user_id=None, now=None):
    now = now or utc_now()
    plan = SubscriptionPlan.query.filter_by(key="trial", active=False).one()
    subscription = BusinessSubscription(
        business_id=business_id,
        plan_id=plan.id,
        status="trialing",
        trial_started_at=now,
        trial_ends_at=now + timedelta(days=TRIAL_LENGTH_DAYS),
        created_at=now,
        updated_at=now,
    )
    db.session.add(subscription)
    db.session.flush()
    add_subscription_history(
        subscription,
        "trial_started",
        actor_user_id=actor_user_id,
        details=f"plan={plan.key};trial_days={TRIAL_LENGTH_DAYS}",
    )
    return subscription


def add_calendar_month(value):
    month_index = value.month
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return value.replace(year=year, month=month, day=min(value.day, monthrange(year, month)[1]))


def start_or_extend_paid_period(subscription, plan, now=None):
    now = now or utc_now()
    period_start = subscription.current_period_end
    if period_start is None or period_start <= now:
        period_start = now
    subscription.plan_id = plan.id
    subscription.status = "active"
    subscription.trial_ends_at = None
    subscription.current_period_start = period_start
    subscription.current_period_end = add_calendar_month(period_start)
    subscription.updated_at = now
    return subscription
