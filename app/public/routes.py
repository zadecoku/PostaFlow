import json

from flask import Blueprint, current_app, render_template

from ..models import SubscriptionPlan

public_bp = Blueprint("public", __name__)
PUBLIC_FEATURE_LABELS = {
    "core": "Porosi, klientë dhe produkte",
    "shipping": "Dërgesa dhe korrierë",
    "returns": "Menaxhimi i kthimeve",
    "reconciliation": "Rakordimi i pagesave",
    "expenses": "Menaxhimi i shpenzimeve",
    "financial_analytics": "Analitika financiare",
    "reports": "Raporte biznesi",
    "team_management": "Menaxhimi i ekipit",
}


@public_bp.route("/")
def home():
    plans = SubscriptionPlan.query.filter(
        SubscriptionPlan.active.is_(True),
        SubscriptionPlan.key.in_(("starter", "professional", "business")),
    ).order_by(SubscriptionPlan.monthly_price).all()
    return render_template(
        "public/home.html",
        plans=plans,
        plan_features={
            plan.id: [
                PUBLIC_FEATURE_LABELS[feature]
                for feature in json.loads(plan.features_json)
                if feature in PUBLIC_FEATURE_LABELS
            ]
            for plan in plans
        },
        plan_limits={
            plan.id: json.loads(plan.usage_limits_json).get("users")
            for plan in plans
        },
        public_contact_email=current_app.config["PUBLIC_CONTACT_EMAIL"],
    )


# --- Phase 6.4: legal drafts ---------------------------------------------------
# DRAFTS ONLY. Content reflects implemented behaviour and must be reviewed by a
# qualified lawyer before commercial launch (see docs/LEGAL_ASSUMPTIONS.md).

from ..legal import LEGAL_DOCUMENTS, LEGAL_LAST_UPDATED


def _legal(template):
    config = current_app.config
    return render_template(
        f"public/legal/{template}.html",
        legal={
            "entity": config.get("LEGAL_ENTITY_NAME", ""),
            "nipt": config.get("LEGAL_NIPT", ""),
            "address": config.get("LEGAL_ADDRESS", ""),
            "privacy_email": config.get("PRIVACY_CONTACT_EMAIL", ""),
            "contact_email": config.get("PUBLIC_CONTACT_EMAIL", ""),
            "updated": LEGAL_LAST_UPDATED,
            "version": LEGAL_DOCUMENTS.get(template, {}).get("version"),
        },
    )


@public_bp.route("/privatesia")
def privacy():
    return _legal("privacy")


@public_bp.route("/kushtet")
def terms():
    return _legal("terms")


@public_bp.route("/politika-e-abonimit")
def subscription_policy():
    return _legal("subscription")


@public_bp.route("/anulimi")
def cancellation_policy():
    return _legal("cancellation")


@public_bp.route("/cookies")
def cookies():
    return _legal("cookies")
