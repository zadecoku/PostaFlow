from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import SupportTicket, SupportTicketMessage
from ..notification_service import utc_now
from ..support_service import (
    BODY_MAX, CATEGORIES, PRIORITIES, STATUSES, SUBJECT_MAX, clean_text, message_rate_limited,
    public_messages, tenant_ticket_query, ticket_rate_limited, validate_body, validate_ticket,
)
from ..tenant import current_business, membership_has_permission


support_bp = Blueprint("support", __name__, url_prefix="/support")


def _can_see_all():
    return membership_has_permission(g.membership, "manage_settings")


def _ticket_or_404(ticket_id):
    business = current_business()
    ticket = tenant_ticket_query(business.id, current_user.id, _can_see_all()).filter(
        SupportTicket.id == ticket_id
    ).first()
    if ticket is None:
        abort(404)
    return ticket


@support_bp.route("/")
@login_required
def index():
    business = current_business()
    status = request.args.get("status", "")
    query = tenant_ticket_query(business.id, current_user.id, _can_see_all())
    if status in STATUSES:
        query = query.filter(SupportTicket.status == status)
    tickets = query.order_by(SupportTicket.last_activity_at.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=20, error_out=False
    )
    return render_template(
        "support/index.html", tickets=tickets, status=status, statuses=STATUSES,
        categories=CATEGORIES, priorities=PRIORITIES, can_see_all=_can_see_all(),
    )


@support_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    business = current_business()
    form = {"subject": "", "category": "other", "priority": "normal", "body": ""}
    if request.method == "POST":
        form = {
            "subject": clean_text(request.form.get("subject"), SUBJECT_MAX),
            "category": request.form.get("category", ""),
            "priority": request.form.get("priority", ""),
            "body": clean_text(request.form.get("body"), BODY_MAX),
        }
        errors = validate_ticket(form["subject"], form["category"], form["priority"], form["body"])
        if not errors and ticket_rate_limited(current_user.id):
            errors.append("Keni hapur shumë kërkesa në një kohë të shkurtër. Provoni përsëri më vonë.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("support/new.html", form=form, categories=CATEGORIES, priorities=PRIORITIES), 400
        now = utc_now()
        ticket = SupportTicket(
            business_id=business.id, created_by_id=current_user.id, subject=form["subject"],
            category=form["category"], priority=form["priority"], status="open",
            created_at=now, updated_at=now, last_activity_at=now,
        )
        db.session.add(ticket)
        db.session.flush()
        db.session.add(SupportTicketMessage(
            ticket_id=ticket.id, business_id=business.id, author_id=current_user.id,
            body=form["body"], created_at=now,
        ))
        db.session.commit()
        flash("Kërkesa për mbështetje u dërgua. Do të njoftoheni kur të ketë përgjigje.", "success")
        return redirect(url_for("support.detail", ticket_id=ticket.id))
    return render_template("support/new.html", form=form, categories=CATEGORIES, priorities=PRIORITIES)


@support_bp.route("/<int:ticket_id>")
@login_required
def detail(ticket_id):
    ticket = _ticket_or_404(ticket_id)
    return render_template(
        "support/detail.html", ticket=ticket, messages=public_messages(ticket),
        statuses=STATUSES, categories=CATEGORIES, priorities=PRIORITIES,
    )


@support_bp.route("/<int:ticket_id>/reply", methods=["POST"])
@login_required
def reply(ticket_id):
    ticket = _ticket_or_404(ticket_id)
    if ticket.status == "closed":
        flash("Kërkesa është e mbyllur. Hapni një kërkesë të re nëse keni nevojë për ndihmë.", "warning")
        return redirect(url_for("support.detail", ticket_id=ticket.id))
    body = clean_text(request.form.get("body"), BODY_MAX)
    errors = validate_body(body)
    if not errors and message_rate_limited(current_user.id):
        errors.append("Keni dërguar shumë mesazhe në një kohë të shkurtër. Provoni përsëri më vonë.")
    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("support.detail", ticket_id=ticket.id))
    now = utc_now()
    db.session.add(SupportTicketMessage(
        ticket_id=ticket.id, business_id=ticket.business_id, author_id=current_user.id,
        body=body, created_at=now,
    ))
    if ticket.status in ("awaiting_customer", "resolved"):
        ticket.status = "open"
    ticket.last_activity_at = now
    ticket.updated_at = now
    db.session.commit()
    flash("Mesazhi u dërgua.", "success")
    return redirect(url_for("support.detail", ticket_id=ticket.id))


@support_bp.route("/<int:ticket_id>/close", methods=["POST"])
@login_required
def close(ticket_id):
    ticket = _ticket_or_404(ticket_id)
    if ticket.status != "closed":
        now = utc_now()
        ticket.status = "closed"
        ticket.closed_at = now
        ticket.updated_at = now
        db.session.commit()
    flash("Kërkesa u mbyll.", "success")
    return redirect(url_for("support.detail", ticket_id=ticket.id))
