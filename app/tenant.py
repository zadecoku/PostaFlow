from functools import wraps
from flask import abort, g, has_request_context, request, session
from flask_login import current_user, login_required
from sqlalchemy import event
from sqlalchemy.orm import Session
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


def _resolve_permission_keys(membership):
    """All permission keys granted to a membership: role grants plus overrides."""
    permissions = {p.id: p.key for p in Permission.query.all()}
    granted = {
        permissions[row.permission_id]
        for row in RolePermission.query.filter_by(role_id=membership.role_id).all()
        if row.permission_id in permissions
    }
    for override in MembershipPermission.query.filter_by(membership_id=membership.id).all():
        key = permissions.get(override.permission_id)
        if key is None:
            continue
        if override.granted:
            granted.add(key)
        else:
            granted.discard(key)
    return frozenset(granted)


def membership_permission_keys(membership):
    """Granted keys, resolved once per request (3 queries instead of 3 per check).

    The cache lives on the current request only, so a permission change is
    visible from the next request on.
    """
    if membership is None:
        return frozenset()
    if not has_request_context():
        return _resolve_permission_keys(membership)
    cache = request.environ.setdefault("postaflow.permission_cache", {})
    cache_key = (membership.id, membership.role_id)
    if cache_key not in cache:
        cache[cache_key] = _resolve_permission_keys(membership)
    return cache[cache_key]


def clear_permission_cache():
    if has_request_context():
        request.environ.pop("postaflow.permission_cache", None)


_PERMISSION_MODELS = (Permission, RolePermission, MembershipPermission, BusinessMembership)


@event.listens_for(Session, "after_flush")
def _invalidate_permission_cache(session, _flush_context):
    """Drop cached grants as soon as any permission-related row changes."""
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if isinstance(obj, _PERMISSION_MODELS):
            clear_permission_cache()
            return


def membership_has_permission(membership, permission_key):
    return permission_key in membership_permission_keys(membership)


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
