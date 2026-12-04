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
