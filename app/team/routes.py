import hashlib
import secrets
from datetime import timedelta

from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, abort, flash, redirect, render_template, request, session, url_for,
)
from flask_login import current_user, login_required, login_user
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import (
    BusinessMembership, BusinessSubscription, MembershipPermission, Permission, Role,
    SubscriptionPlan, TeamAuditLog, TeamInvitation, User,
)
from ..subscriptions.service import (
    enforce_quota, subscription_allows, usage_limit_allows, utc_now,
)
from ..tenant import SubscriptionAccessError, current_business, require_permission


from ..security import rate_limited, secure_password, start_user_session

team_bp = Blueprint("team", __name__, url_prefix="/team")
INVITATION_LENGTH_DAYS = 7
ASSIGNABLE_ROLES = {"employee", "sales", "warehouse", "finance"}
NON_DELEGABLE_PERMISSIONS = {"manage_team", "manage_subscription", "manage_settings"}


def _token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _valid_invitation(token):
    if not token or len(token) > 128:
        abort(404)
    invitation = TeamInvitation.query.filter_by(token_hash=_token_digest(token)).first()
    if invitation is None or invitation.accepted_at is not None or invitation.revoked_at is not None:
        abort(404)
    if invitation.expires_at <= utc_now():
        abort(410)
    return invitation


def _log_team_action(business_id, action, details=None, subject_user_id=None):
    db.session.add(TeamAuditLog(
        business_id=business_id,
        actor_user_id=current_user.id,
        subject_user_id=subject_user_id,
        action=action,
        details=details,
    ))


def _active_member_count(business_id):
    return BusinessMembership.query.filter_by(
        business_id=business_id,
        active=True,
    ).count()


def _pending_invitation_count(business_id, now=None):
    now = now or utc_now()
    return TeamInvitation.query.filter(
        TeamInvitation.business_id == business_id,
        TeamInvitation.accepted_at.is_(None),
        TeamInvitation.revoked_at.is_(None),
        TeamInvitation.expires_at > now,
    ).count()


def _can_add_user(business_id, subscription, reserved_invitation_id=None):
    usage = _active_member_count(business_id) + _pending_invitation_count(business_id)
    if reserved_invitation_id is not None:
        usage -= 1
    return usage_limit_allows(subscription, "users", usage)


@team_bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    business = current_business()
    require_permission("manage_team")
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    now = utc_now()

    if request.method == "POST":
        if rate_limited("team-invite", 20, 3600, identity=f"business:{business.id}"):
            flash("Shumë ftesa brenda një ore. Provoni përsëri më vonë.", "error")
            return redirect(url_for("team.index"))
        try:
            email = validate_email(
                request.form.get("email", ""),
                check_deliverability=False,
            ).normalized.lower()
        except EmailNotValidError:
            flash("Adresa e email-it nuk është e vlefshme.", "error")
            return redirect(url_for("team.index"))

        role_name = request.form.get("role", "").strip()
        if role_name not in ASSIGNABLE_ROLES:
            abort(400)
        role = Role.query.filter_by(name=role_name).first()
        if role is None:
            abort(400)
        existing_user = User.query.filter_by(email=email).first()
        if existing_user and BusinessMembership.query.filter_by(
            business_id=business.id,
            user_id=existing_user.id,
            active=True,
        ).first():
            flash("Ky përdorues është tashmë anëtar aktiv i biznesit.", "error")
            return redirect(url_for("team.index"))
        pending = TeamInvitation.query.filter(
            TeamInvitation.business_id == business.id,
            TeamInvitation.email == email,
            TeamInvitation.accepted_at.is_(None),
            TeamInvitation.revoked_at.is_(None),
            TeamInvitation.expires_at > now,
        ).first()
        if pending:
            flash("Ka tashmë një ftesë aktive për këtë email.", "error")
            return redirect(url_for("team.index"))
        if not _can_add_user(business.id, subscription):
            flash("Është arritur kufiri i përdoruesve të planit.", "error")
            return redirect(url_for("team.index"))
        enforce_quota(subscription, business.id, "team")

        token = secrets.token_urlsafe(32)
        invitation = TeamInvitation(
            business_id=business.id,
            email=email,
            role_id=role.id,
            token_hash=_token_digest(token),
            invited_by=current_user.id,
            expires_at=now + timedelta(days=INVITATION_LENGTH_DAYS),
        )
        db.session.add(invitation)
        _log_team_action(
            business.id,
            "invitation_created",
            details=f"email={email};role={role_name}",
        )
        db.session.commit()
        session["issued_invitation_url"] = url_for(
            "team.accept_invitation",
            token=token,
        )
        flash("Ftesa u krijua. Kopjoni lidhjen e sigurt për t'ia dërguar punonjësit.", "success")
        return redirect(url_for("team.index"))

    members = BusinessMembership.query.filter_by(
        business_id=business.id,
    ).order_by(BusinessMembership.active.desc(), BusinessMembership.id.asc()).all()
    invitations = TeamInvitation.query.filter_by(
        business_id=business.id,
        accepted_at=None,
        revoked_at=None,
    ).order_by(TeamInvitation.created_at.desc()).all()
    audit_logs = TeamAuditLog.query.filter_by(
        business_id=business.id,
    ).order_by(TeamAuditLog.created_at.desc()).limit(50).all()
    roles = Role.query.filter(Role.name.in_(ASSIGNABLE_ROLES)).order_by(Role.name).all()
    overrides = MembershipPermission.query.join(BusinessMembership).filter(
        BusinessMembership.business_id == business.id,
    ).all()
    permission_overrides = {
        (override.membership_id, override.permission.key): override.granted
        for override in overrides
    }
    permissions = Permission.query.filter(
        Permission.key.notin_(NON_DELEGABLE_PERMISSIONS)
    ).order_by(Permission.key).all()
    issued_invitation_url = session.pop("issued_invitation_url", None)
    return render_template(
        "team/index.html",
        members=members,
        invitations=invitations,
        audit_logs=audit_logs,
        roles=roles,
        permissions=permissions,
        permission_overrides=permission_overrides,
        issued_invitation_url=issued_invitation_url,
        now=now,
    )


@team_bp.route("/invitations/<int:invitation_id>/revoke", methods=["POST"])
@login_required
def revoke_invitation(invitation_id):
    business = current_business()
    require_permission("manage_team")
    invitation = TeamInvitation.query.filter_by(
        id=invitation_id,
        business_id=business.id,
        accepted_at=None,
        revoked_at=None,
    ).first()
    if invitation is None:
        abort(404)
    invitation.revoked_at = utc_now()
    _log_team_action(
        business.id,
        "invitation_revoked",
        details=f"email={invitation.email}",
    )
    db.session.commit()
    flash("Ftesa u anulua.", "success")
    return redirect(url_for("team.index"))


@team_bp.route("/memberships/<int:membership_id>/role", methods=["POST"])
@login_required
def update_role(membership_id):
    business = current_business()
    require_permission("manage_team")
    membership = BusinessMembership.query.filter_by(
        id=membership_id,
        business_id=business.id,
    ).first()
    if membership is None:
        abort(404)
    if membership.user_id == current_user.id:
        abort(403)
    role_name = request.form.get("role", "").strip()
    if role_name not in ASSIGNABLE_ROLES:
        abort(400)
    role = Role.query.filter_by(name=role_name).first()
    if role is None:
        abort(400)
    old_role = membership.role.name
    membership.role_id = role.id
    _log_team_action(
        business.id,
        "role_changed",
        details=f"from={old_role};to={role_name}",
        subject_user_id=membership.user_id,
    )
    db.session.commit()
    flash("Roli i punonjësit u përditësua.", "success")
    return redirect(url_for("team.index"))


@team_bp.route("/memberships/<int:membership_id>/permissions", methods=["POST"])
@login_required
def update_permission(membership_id):
    business = current_business()
    require_permission("manage_team")
    membership = BusinessMembership.query.filter_by(
        id=membership_id,
        business_id=business.id,
    ).first()
    if membership is None:
        abort(404)
    if membership.user_id == current_user.id:
        abort(403)
    permission_key = request.form.get("permission", "").strip()
    if permission_key in NON_DELEGABLE_PERMISSIONS:
        abort(403)
    permission = Permission.query.filter_by(key=permission_key).first()
    if permission is None:
        abort(400)
    decision = request.form.get("decision", "")
    if decision not in {"grant", "deny", "inherit"}:
        abort(400)
    override = MembershipPermission.query.filter_by(
        membership_id=membership.id,
        permission_id=permission.id,
    ).first()
    if decision == "inherit":
        if override is not None:
            db.session.delete(override)
    elif override is None:
        db.session.add(MembershipPermission(
            membership_id=membership.id,
            permission_id=permission.id,
            granted=decision == "grant",
        ))
    else:
        override.granted = decision == "grant"
    _log_team_action(
        business.id,
        "permission_updated",
        details=f"permission={permission_key};decision={decision}",
        subject_user_id=membership.user_id,
    )
    db.session.commit()
    flash("Leja e punonjësit u përditësua.", "success")
    return redirect(url_for("team.index"))


@team_bp.route("/memberships/<int:membership_id>/deactivate", methods=["POST"])
@login_required
def deactivate_member(membership_id):
    business = current_business()
    require_permission("manage_team")
    membership = BusinessMembership.query.filter_by(
        id=membership_id,
        business_id=business.id,
    ).first()
    if membership is None:
        abort(404)
    if membership.user_id == current_user.id or membership.role.name == "owner":
        abort(403)
    membership.active = False
    _log_team_action(
        business.id,
        "member_deactivated",
        subject_user_id=membership.user_id,
    )
    db.session.commit()
    flash("Qasja e punonjësit u çaktivizua.", "success")
    return redirect(url_for("team.index"))


@team_bp.route("/invite/<token>", methods=["GET", "POST"])
def accept_invitation(token):
    if request.method == "POST" and rate_limited("invite-accept-ip", 10, 900):
        abort(429)
    invitation = _valid_invitation(token)
    if current_user.is_authenticated and current_user.email.lower() != invitation.email:
        abort(403)

    if request.method == "GET":
        return render_template(
            "team/accept_invitation.html",
            invitation=invitation,
            account_exists=User.query.filter_by(email=invitation.email).first() is not None,
        )

    user = User.query.filter_by(email=invitation.email).first()
    if current_user.is_authenticated:
        user = User.query.filter_by(id=current_user.id, active=True).first()
        if user is None or user.email.lower() != invitation.email:
            abort(403)
    elif user is not None:
        session["pending_team_invitation"] = token
        flash("Hyni në llogarinë që përputhet me email-in e ftesës.", "warning")
        return redirect(url_for("auth.login"))
    else:
        name = request.form.get("name", "").strip()
        password = request.form.get("password", "")
        if not name or len(name) > 120 or not secure_password(password):
            flash("Emri është i detyrueshëm dhe fjalëkalimi duhet të ketë të paktën 10 karaktere, një shkronjë dhe një numër.", "error")
            return render_template(
                "team/accept_invitation.html",
                invitation=invitation,
                account_exists=False,
            )
        user = User(name=name, email=invitation.email)
        user.set_password(password)
        user.email_verified_at = utc_now()
        db.session.add(user)
        db.session.flush()

    subscription = BusinessSubscription.query.filter_by(
        business_id=invitation.business_id,
    ).first()
    if not subscription_allows(subscription, "manage_team"):
        raise SubscriptionAccessError(
            description="Plani i biznesit nuk lejon ftesa të reja për ekipin."
        )
    if not _can_add_user(
        invitation.business_id,
        subscription,
        reserved_invitation_id=invitation.id,
    ):
        abort(409, description="Është arritur kufiri i përdoruesve të planit.")

    membership = BusinessMembership.query.filter_by(
        business_id=invitation.business_id,
        user_id=user.id,
    ).first()
    if membership is None:
        membership = BusinessMembership(
            business_id=invitation.business_id,
            user_id=user.id,
            role_id=invitation.role_id,
            active=True,
        )
        db.session.add(membership)
    elif membership.active:
        abort(409)
    else:
        membership.role_id = invitation.role_id
        membership.active = True

    invitation.accepted_at = utc_now()
    db.session.add(TeamAuditLog(
        business_id=invitation.business_id,
        actor_user_id=user.id,
        subject_user_id=user.id,
        action="invitation_accepted",
        details=f"role={invitation.role.name}",
    ))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    start_user_session(user)
    session["active_business_id"] = invitation.business_id
    flash("Ftesa u pranua me sukses.", "success")
    return redirect(url_for("dashboard.index"))
