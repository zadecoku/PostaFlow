from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import EmailOutbox
from ..notification_service import (
    CATEGORIES, mark_all_read, mark_read, maybe_scan, preferences_for, safe_link,
    save_preferences, visible_categories, visible_for,
)
from ..tenant import current_business


notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.route("/")
@login_required
def index():
    business = current_business()
    maybe_scan(business)
    show = request.args.get("show", "all")
    page = request.args.get("page", 1, type=int)
    pagination = visible_for(g.membership, unread_only=(show == "unread")).paginate(
        page=page, per_page=25, error_out=False
    )
    return render_template(
        "notifications/index.html",
        pagination=pagination,
        show=show,
        categories=CATEGORIES,
    )


@notifications_bp.route("/<int:notification_id>/read", methods=["POST"])
@login_required
def read(notification_id):
    current_business()
    notification = mark_read(g.membership, notification_id)
    if notification is None:
        abort(404)
    db.session.commit()
    if request.form.get("open") and safe_link(notification.link_path):
        return redirect(notification.link_path)
    return redirect(url_for("notifications.index", show=request.form.get("show", "all")))


@notifications_bp.route("/read-all", methods=["POST"])
@login_required
def read_all():
    current_business()
    count = mark_all_read(g.membership)
    db.session.commit()
    flash(f"{count} njoftime u shënuan si të lexuara." if count else "Nuk ka njoftime të palexuara.", "success")
    return redirect(url_for("notifications.index"))


@notifications_bp.route("/preferences", methods=["GET", "POST"])
@login_required
def preferences():
    business = current_business()
    categories = visible_categories(g.membership)
    if request.method == "POST":
        values = {
            category: {
                "in_app": request.form.get(f"{category}_in_app") == "on",
                "email": request.form.get(f"{category}_email") == "on",
            }
            for category in categories
        }
        save_preferences(business.id, current_user.id, values, categories)
        db.session.commit()
        flash("Preferencat e njoftimeve u ruajtën.", "success")
        return redirect(url_for("notifications.preferences"))
    prefs = preferences_for(business.id, current_user.id)
    return render_template(
        "notifications/preferences.html",
        categories=[(key, CATEGORIES[key]["label"], prefs[key]) for key in categories],
        emails_enabled=current_app.config.get("NOTIFICATION_EMAILS_ENABLED", False),
    )


@notifications_bp.route("/dev-email-outbox")
@login_required
def dev_email_outbox():
    if current_app.config.get("APP_ENV") != "development":
        abort(404)
    business = current_business()
    entries = EmailOutbox.query.filter_by(
        business_id=business.id, user_id=current_user.id
    ).order_by(EmailOutbox.created_at.desc()).limit(50).all()
    return render_template("notifications/dev_outbox.html", entries=entries)
