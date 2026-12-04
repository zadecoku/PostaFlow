from flask import Blueprint, flash, g, redirect, render_template, url_for
from flask_login import login_required

from ..extensions import db
from ..notification_service import ensure_business_settings, utc_now
from ..onboarding_service import checklist
from ..tenant import current_business, require_permission


onboarding_bp = Blueprint("onboarding", __name__, url_prefix="/onboarding")


@onboarding_bp.route("/")
@login_required
def index():
    business = current_business()
    return render_template("onboarding/index.html", onboarding=checklist(business, g.membership))


@onboarding_bp.route("/dismiss", methods=["POST"])
@login_required
def dismiss():
    require_permission("manage_settings", allow_expired=True)
    business = current_business()
    ensure_business_settings(business).onboarding_dismissed_at = utc_now()
    db.session.commit()
    flash("Lista e fillimit u fsheh nga paneli. Mund ta rikthehni nga faqja e listës së fillimit.", "success")
    return redirect(url_for("dashboard.index"))


@onboarding_bp.route("/restore", methods=["POST"])
@login_required
def restore():
    require_permission("manage_settings", allow_expired=True)
    business = current_business()
    ensure_business_settings(business).onboarding_dismissed_at = None
    db.session.commit()
    flash("Lista e fillimit u rikthye në panel.", "success")
    return redirect(url_for("onboarding.index"))
