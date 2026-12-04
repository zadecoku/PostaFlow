"""Onboarding checklist computed from real business records (nothing stored per step)."""
from .models import (
    BusinessMembership, BusinessSubscription, Courier, Customer, Order, Product,
    Shipment, SubscriptionPayment, TeamInvitation,
)
from .notification_service import allowed_permission_keys


def _exists(model, business_id):
    return model.query.filter_by(business_id=business_id).first() is not None


def checklist(business, membership):
    settings = business.settings
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    team_done = (
        BusinessMembership.query.filter_by(business_id=business.id).count() > 1
        or _exists(TeamInvitation, business.id)
    )
    subscription_done = subscription is not None and (
        subscription.status in ("active", "grandfathered") or _exists(SubscriptionPayment, business.id)
    )
    steps = [
        {
            "key": "profile", "title": "Plotësoni profilin e biznesit",
            "description": "Shtoni adresën dhe email-in e kontaktit të biznesit.",
            "done": bool(settings and settings.address and settings.contact_email),
            "endpoint": "settings.index", "permission": "manage_settings", "optional": False,
        },
        {
            "key": "product", "title": "Shtoni produktin e parë",
            "description": "Regjistroni produktet me çmimin, koston dhe stokun fillestar.",
            "done": _exists(Product, business.id),
            "endpoint": "products.new", "permission": "manage_products", "optional": False,
        },
        {
            "key": "customer", "title": "Shtoni klientin e parë",
            "description": "Ruani të dhënat e kontaktit dhe adresën e dorëzimit.",
            "done": _exists(Customer, business.id),
            "endpoint": "customers.new", "permission": "manage_customers", "optional": False,
        },
        {
            "key": "courier", "title": "Shtoni një korrier",
            "description": "Vendosni tarifat e dorëzimit dhe kthimit.",
            "done": _exists(Courier, business.id),
            "endpoint": "couriers.new", "permission": "manage_couriers", "optional": False,
        },
        {
            "key": "order", "title": "Krijoni porosinë e parë",
            "description": "Porosia rezervon stokun dhe ruan çmimet historike.",
            "done": _exists(Order, business.id),
            "endpoint": "orders.new", "permission": "create_orders", "optional": False,
        },
        {
            "key": "shipment", "title": "Krijoni dërgesën e parë",
            "description": "Lidhni porosinë me korrierin dhe numrin e gjurmimit.",
            "done": _exists(Shipment, business.id),
            "endpoint": "shipments.new", "permission": "manage_shipments", "optional": False,
        },
        {
            "key": "team", "title": "Ftoni një anëtar të ekipit",
            "description": "Caktoni role dhe leje për punonjësit.",
            "done": team_done,
            "endpoint": "team.index", "permission": "manage_team", "optional": True,
        },
        {
            "key": "subscription", "title": "Rishikoni abonimin",
            "description": "Kontrolloni planin, kufijtë dhe dërgoni kërkesën e rinovimit kur të jeni gati.",
            "done": subscription_done,
            "endpoint": "subscriptions.index", "permission": "manage_subscription", "optional": True,
        },
    ]
    allowed = allowed_permission_keys(membership, {step["permission"] for step in steps})
    for step in steps:
        step["can_act"] = step["permission"] in allowed
    required = [step for step in steps if not step["optional"]]
    completed = sum(1 for step in steps if step["done"])
    return {
        "steps": steps,
        "completed": completed,
        "total": len(steps),
        "percent": round(completed * 100 / len(steps)),
        "required_complete": all(step["done"] for step in required),
        "dismissed": bool(settings and settings.onboarding_dismissed_at),
    }
