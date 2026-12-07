"""Account privacy: accepted legal documents, own-data export and data requests.

Requests are recorded for review by a platform administrator. Nothing here
deletes data: deletion requests are only recorded and answered manually until a
retention and deletion policy is approved (see docs/LEGAL_ASSUMPTIONS.md).
"""
import json
from datetime import datetime, timezone

from flask import Blueprint, Response, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..legal import LEGAL_DOCUMENTS, pending_documents
from ..models import (
    BusinessMembership, DataRequest, LegalAcceptance, Notification, SupportTicket,
)
from ..security import rate_limited
from ..tenant import current_business

privacy_bp = Blueprint("privacy", __name__, url_prefix="/settings/privacy")

REQUEST_TYPES = {
    "access": "Qasje në të dhënat e mia",
    "deletion": "Fshirje e të dhënave të mia",
    "account_closure": "Mbyllje e llogarisë",
}
REQUEST_STATUSES = {
    "submitted": "Dërguar",
    "in_review": "Në shqyrtim",
    "completed": "Përfunduar",
    "rejected": "Refuzuar",
}
OPEN_STATUSES = ("submitted", "in_review")
DETAILS_MAX = 2000


def _iso(value):
    return value.replace(tzinfo=None).isoformat(timespec="seconds") + "Z" if value else None


@privacy_bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    business = current_business()
    if request.method == "POST":
        request_type = request.form.get("request_type", "")
        details = (request.form.get("details", "") or "").strip()
        if request_type not in REQUEST_TYPES:
            flash("Zgjidhni llojin e kërkesës.", "error")
            return redirect(url_for("privacy.index"))
        if len(details) > DETAILS_MAX:
            flash(f"Përshkrimi mund të ketë deri në {DETAILS_MAX} karaktere.", "error")
            return redirect(url_for("privacy.index"))
        if DataRequest.query.filter(
            DataRequest.user_id == current_user.id,
            DataRequest.request_type == request_type,
            DataRequest.status.in_(OPEN_STATUSES),
        ).first():
            flash("Keni tashmë një kërkesë të hapur të këtij lloji.", "warning")
            return redirect(url_for("privacy.index"))
        if rate_limited("data-request", 5, 86400, identity=f"user:{current_user.id}"):
            flash("Shumë kërkesa brenda një dite. Provoni përsëri më vonë.", "error")
            return redirect(url_for("privacy.index"))
        db.session.add(DataRequest(
            user_id=current_user.id, business_id=business.id,
            request_type=request_type, details=details,
        ))
        db.session.commit()
        flash("Kërkesa u regjistrua. Administratori i platformës do ta shqyrtojë.", "success")
        return redirect(url_for("privacy.index"))

    acceptances = LegalAcceptance.query.filter_by(user_id=current_user.id).order_by(
        LegalAcceptance.accepted_at.desc()
    ).all()
    requests_ = DataRequest.query.filter_by(user_id=current_user.id).order_by(
        DataRequest.created_at.desc()
    ).all()
    return render_template(
        "privacy/index.html", acceptances=acceptances, data_requests=requests_,
        documents=LEGAL_DOCUMENTS, pending=pending_documents(current_user),
        request_types=REQUEST_TYPES, request_statuses=REQUEST_STATUSES,
    )


@privacy_bp.route("/export.json")
@login_required
def export_json():
    """The signed-in user's own account data (not the business's records)."""
    current_business()
    user = current_user
    memberships = BusinessMembership.query.filter_by(user_id=user.id).all()
    payload = {
        "generated_at": _iso(datetime.now(timezone.utc)),
        "note": "Të dhënat e llogarisë suaj personale në PostaFlow. Të dhënat e biznesit "
                "(porositë, klientët, etj.) eksportohen nga moduli përkatës nga pronari.",
        "profile": {
            "name": user.name,
            "email": user.email,
            "email_verified_at": _iso(user.email_verified_at),
            "active": bool(user.active),
        },
        "memberships": [
            {"business": m.business.name, "role": m.role.name if m.role else None, "active": bool(m.active)}
            for m in memberships
        ],
        "legal_acceptances": [
            {"document": a.document, "version": a.version, "accepted_at": _iso(a.accepted_at)}
            for a in LegalAcceptance.query.filter_by(user_id=user.id).order_by(LegalAcceptance.id)
        ],
        "data_requests": [
            {"type": r.request_type, "status": r.status, "created_at": _iso(r.created_at),
             "handled_at": _iso(r.handled_at), "resolution_note": r.resolution_note}
            for r in DataRequest.query.filter_by(user_id=user.id).order_by(DataRequest.id)
        ],
        "notifications": [
            {"title": n.title, "category": n.category, "created_at": _iso(n.created_at),
             "read_at": _iso(n.read_at)}
            for n in Notification.query.filter_by(user_id=user.id).order_by(Notification.id)
        ],
        "support_tickets": [
            {"subject": t.subject, "status": t.status, "created_at": _iso(t.created_at)}
            for t in SupportTicket.query.filter_by(created_by_id=user.id).order_by(SupportTicket.id)
        ],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return Response(body, mimetype="application/json", headers={
        "Content-Disposition": "attachment; filename=te-dhenat-e-llogarise.json",
    })


@privacy_bp.route("/accept", methods=["GET", "POST"])
@login_required
def accept():
    """Accept the current versions of the legal documents (re-acceptance)."""
    from ..legal import record_acceptance

    pending = pending_documents(current_user)
    if request.method == "POST":
        if request.form.get("accept_terms") != "yes":
            flash("Duhet të pranoni dokumentet për të vazhduar.", "error")
            return redirect(url_for("privacy.accept"))
        record_acceptance(current_user, pending)
        db.session.commit()
        flash("Pranimi u regjistrua.", "success")
        return redirect(url_for("dashboard.index"))
    return render_template("privacy/accept.html", pending=pending, documents=LEGAL_DOCUMENTS)


ENFORCEMENT_EXEMPT_PREFIXES = ("privacy.", "public.", "auth.", "help.", "ops.", "static")


def enforce_legal_acceptance():
    """When LEGAL_ACCEPTANCE_ENFORCED is on, signed-in users must accept changed documents."""
    from flask import current_app

    if not current_app.config.get("LEGAL_ACCEPTANCE_ENFORCED"):
        return None
    if not current_user.is_authenticated or current_user.platform_admin:
        return None
    endpoint = request.endpoint or ""
    if endpoint.startswith(ENFORCEMENT_EXEMPT_PREFIXES):
        return None
    if pending_documents(current_user):
        return redirect(url_for("privacy.accept"))
    return None
