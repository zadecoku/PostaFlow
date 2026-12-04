from functools import wraps
from flask import abort, g, session
from flask_login import current_user, login_required
from werkzeug.exceptions import HTTPException
from .models import (
    Business, BusinessMembership, BusinessSubscription, MembershipPermission, Permission,
    RolePermission, User,
)
from .subscriptions.service import effective_subscription_status, subscription_allows


class SubscriptionAccessError(HTTPException):
    code = 402
    description = "The current subscription does not allow this action."


def current_business():
    if not current_user.is_authenticated:
        abort(401)

    active_user = User.query.filter_by(id=current_user.id, active=True).first()
    if active_user is None:
        abort(403)

    memberships = {
        membership.business_id: membership
        for membership in BusinessMembership.query.join(Business).filter(
            BusinessMembership.user_id == active_user.id,
            BusinessMembership.active.is_(True),
            Business.active.is_(True),
        ).all()
    }
    if not memberships:
        abort(403)

    business_id = session.get("active_business_id")
    if business_id is None:
        membership = min(memberships.values(), key=lambda item: item.business_id)
        session["active_business_id"] = membership.business_id
    else:
        membership = memberships.get(business_id)
        if membership is None:
            session.pop("active_business_id", None)
            abort(403)

    g.business = membership.business
    g.membership = membership
    return g.business


def require_permission(*permission_keys, allow_expired=False):
    if not permission_keys:
        raise ValueError("At least one permission key is required.")
    business = current_business()
    membership = g.membership
    if membership.business_id != business.id:
        abort(403)

    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    for permission_key in permission_keys:
        if not membership_has_permission(membership, permission_key):
            abort(403)
        if not subscription_allows(subscription, permission_key, allow_expired=allow_expired):
            status = effective_subscription_status(subscription) if subscription else None
            message = (
                "Abonimi ka skaduar. Qasja për ndryshime kufizohet derisa të konfirmohet rinovimi."
                if status == "expired"
                else "Ky funksion nuk përfshihet në planin aktual të abonimit."
            )
            raise SubscriptionAccessError(description=message)


def membership_has_permission(membership, permission_key):
    permission = Permission.query.filter_by(key=permission_key).first()
    if permission is None:
        return False
    override = MembershipPermission.query.filter_by(
        membership_id=membership.id,
        permission_id=permission.id,
    ).first()
    if override is not None:
        return override.granted
    return RolePermission.query.filter_by(
        role_id=membership.role_id,
        permission_id=permission.id,
    ).first() is not None


def platform_admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        admin = User.query.filter_by(
            id=current_user.id,
            active=True,
            platform_admin=True,
        ).first()
        if admin is None:
            abort(403)
        return view(*args, **kwargs)

    return wrapped
