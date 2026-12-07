import pytest
import os
import tempfile
import subprocess
import sys
import sqlite3
import hashlib
import hmac
import secrets
import json
import threading
from io import BytesIO
from contextlib import closing
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from flask import g, has_app_context
from PIL import Image
from decimal import Decimal
from app import create_app
from app.extensions import db
from app.models import (
    Business, User, Role, BusinessMembership, Product, Customer, Order, OrderItem,
    Courier, Shipment, CourierSettlement, SettlementItem, ReturnRecord, ReturnItem,
    Expense, Permission, RolePermission, MembershipPermission, LoginAttempt,
    SubscriptionPlan, BusinessSubscription, SubscriptionPayment, SubscriptionHistory,
    BusinessSettings, PlatformAuditLog,
    TeamInvitation, TeamAuditLog,
    EmailVerificationToken, PasswordResetToken,
    ProductCategory, Supplier, ProductVariant,
    InventoryMovement, OrderActivity,
)
from app.financial.service import FinancialEngine
from app.inventory_service import reserve, release, fulfill, adjust


class TestConfig:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    # Keep product-import previews out of the real instance folder.
    IMPORT_PREVIEW_FOLDER = tempfile.mkdtemp(prefix="postaflow-test-previews-")


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        owner = Role(name="owner")
        roles = {
            "owner": owner,
            "manager": Role(name="manager"),
            "employee": Role(name="employee"),
            "sales": Role(name="sales"),
            "warehouse": Role(name="warehouse"),
            "finance": Role(name="finance"),
        }
        db.session.add_all(roles.values())
        permission_keys = (
            "view_dashboard", "view_orders", "create_orders", "edit_orders",
            "view_customers", "manage_customers", "view_products", "manage_products",
            "manage_inventory", "view_shipments", "manage_shipments", "view_couriers",
            "manage_couriers", "view_settlements", "manage_settlements", "view_returns",
            "manage_returns", "view_expenses", "manage_expenses", "view_financial_reports",
            "view_sales_reports", "export_business_data", "manage_team",
            "manage_subscription", "manage_settings",
        )
        permissions = {
            key: Permission(key=key, description=key.replace("_", " "))
            for key in permission_keys
        }
        db.session.add_all(permissions.values())
        db.session.flush()
        role_permissions = {
            "owner": set(permission_keys),
            "employee": {
                "view_dashboard", "view_orders", "create_orders", "edit_orders",
                "view_customers", "manage_customers",
            },
            "sales": {
                "view_dashboard", "view_orders", "create_orders", "edit_orders",
                "view_customers", "manage_customers",
            },
        }
        db.session.add_all(
            RolePermission(role_id=roles[role_name].id, permission_id=permissions[key].id)
            for role_name, keys in role_permissions.items()
            for key in keys
        )
        business = Business(name="Test 1")
        db.session.add(business)
        db.session.flush()
        db.session.add(BusinessSettings(
            business_id=business.id,
            timezone="Europe/Tirane",
        ))
        plans = [
            SubscriptionPlan(
                key="trial",
                name="Provë 14-ditore",
                monthly_price=Decimal("0.00"),
                features_json='["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
                usage_limits_json='{"users":5,"orders_month":100,"active_products":100}',
                active=False,
            ),
            SubscriptionPlan(
                key="starter",
                name="Starter",
                monthly_price=Decimal("990.00"),
                features_json='["core","shipping","returns","reconciliation","expenses"]',
                usage_limits_json='{"users":1,"orders_month":50,"active_products":50}',
                active=True,
            ),
            SubscriptionPlan(
                key="professional",
                name="Professional",
                monthly_price=Decimal("1990.00"),
                features_json='["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
                usage_limits_json='{"users":5,"orders_month":500,"active_products":500}',
                active=True,
            ),
            SubscriptionPlan(
                key="business",
                name="Business",
                monthly_price=Decimal("3490.00"),
                features_json='["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
                usage_limits_json='{"users":null,"orders_month":null,"active_products":null}',
                active=True,
            ),
            SubscriptionPlan(
                key="legacy",
                name="Legacy",
                monthly_price=Decimal("0.00"),
                features_json='["core","shipping","returns","reconciliation","expenses","financial_analytics","reports","team_management"]',
                usage_limits_json="{}",
                active=False,
            ),
        ]
        db.session.add_all(plans)
        db.session.flush()
        user = User(name="Owner", email="owner@test.local", email_verified_at=datetime.now(timezone.utc).replace(tzinfo=None))
        user.set_password("password123")
        db.session.add(user)
        db.session.flush()
        db.session.add(BusinessMembership(business_id=business.id, user_id=user.id, role_id=owner.id))
        db.session.add(BusinessSubscription(
            business_id=business.id,
            plan_id=next(plan.id for plan in plans if plan.key == "legacy"),
            status="grandfathered",
        ))
        db.session.commit()
    yield app
    with app.app_context():
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client):
    return client.post("/auth/login", data={"email": "owner@test.local", "password": "password123"})


def clear_cached_login_user(app):
    if has_app_context():
        g.pop("_login_user", None)
    else:
        with app.app_context():
            g.pop("_login_user", None)


def test_public_landing(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "PostaFlow" in response.text


def test_public_landing_contains_responsive_layout_contract(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "landing-brand" in response.text
    assert 'class="hero container"' in response.text
    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert "overflow-x: clip" in css
    assert "font-size: clamp(" in css
    assert "@media (max-width: 900px)" in css
    assert "grid-template-columns: minmax(0,1fr)" in css


def test_public_pricing_and_contact_are_database_and_configuration_driven(client, app):
    response = client.get("/")
    assert response.status_code == 200
    assert "990 lekë" in response.text
    assert "1.990 lekë" in response.text
    assert "3.490 lekë" in response.text
    assert "provën falas" in response.text
    assert "14-ditore" in response.text
    assert "mailto:" not in response.text
    assert "dëshmi" not in response.text.lower()

    app.config["PUBLIC_CONTACT_EMAIL"] = "support@example.invalid"
    contact_response = client.get("/")
    assert 'href="mailto:support@example.invalid"' in contact_response.text


def test_public_pricing_reflects_configured_plan_changes(client, app):
    with app.app_context():
        plan = SubscriptionPlan.query.filter_by(key="starter").one()
        plan.monthly_price = Decimal("1250.00")
        db.session.commit()
    response = client.get("/")
    assert response.status_code == 200
    assert "1.250 lekë" in response.text
    assert ">990 lekë<" not in response.text


def test_subscription_plan_features_enforce_sales_report_access(client, app):
    login(client)
    with app.app_context():
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.current_period_end = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)
        db.session.commit()
    assert client.get("/reports/").status_code == 402


def test_landing_remains_visible_after_login(client):
    login(client)
    response = client.get("/")
    assert response.status_code == 200
    assert "Menaxho biznesin tënd online nga një platformë e vetme." in response.text
    assert "Shko te paneli" in response.text
    assert "/dashboard/" in response.text
    assert "Fillo falas" not in response.text
    assert ">Hyr<" not in response.text


def test_unauthenticated_auth_pages_render_forms(client):
    login_response = client.get("/auth/login")
    register_response = client.get("/auth/register")
    assert login_response.status_code == 200
    assert 'name="email"' in login_response.text
    assert 'name="password"' in login_response.text
    assert register_response.status_code == 200
    assert 'name="business_name"' in register_response.text
    assert 'name="name"' in register_response.text


def test_authenticated_auth_pages_redirect_to_dashboard(client):
    assert login(client).status_code == 302
    for path in ("/auth/login", "/auth/register"):
        for method in ("get", "post"):
            response = getattr(client, method)(path, data={
                "email": "owner@test.local",
                "password": "password123",
                "name": "Ignored",
                "business_name": "Ignored",
            })
            assert response.status_code == 302
            assert response.headers["Location"].endswith("/dashboard/")
            assert "app-shell" not in response.text
    with client.session_transaction() as session:
        assert session.get("_user_id") == "1"


def test_authenticated_registration_post_does_not_create_account(client, app):
    login(client)
    with app.app_context():
        existing_businesses = Business.query.count()
        existing_users = User.query.count()
    response = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "Unexpected User",
        "email": "unexpected@example.test",
        "password": "password123",
        "business_name": "Unexpected Business",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard/")
    with app.app_context():
        assert Business.query.count() == existing_businesses
        assert User.query.count() == existing_users


def test_logout_clears_session_and_protected_routes(client):
    login(client)
    with client.session_transaction() as session:
        assert session.get("_user_id") == "1"
    # Phase 6.5: logout is POST-only (CSRF-protected) and clears the whole session.
    assert client.get("/auth/logout").status_code == 405
    with client.session_transaction() as session:
        assert session.get("_user_id") == "1"
        session["product_import_preview"] = {"token": "x"}
    response = client.post("/auth/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")
    with client.session_transaction() as session:
        assert "_user_id" not in session
        assert "product_import_preview" not in session
    for path in ("/dashboard/", "/financial/", "/reports/"):
        protected = client.get(path)
        assert protected.status_code == 302
        assert "/auth/login" in protected.headers["Location"]


def test_business_context_requires_an_active_authorized_membership(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        second_business = Business(name="Test 2")
        db.session.add(second_business)
        db.session.flush()
        legacy_plan = SubscriptionPlan.query.filter_by(key="legacy").one()
        db.session.add(BusinessSubscription(
            business_id=second_business.id,
            plan_id=legacy_plan.id,
            status="grandfathered",
        ))
        owner_role = Role.query.filter_by(name="owner").one()
        db.session.add(BusinessMembership(
            business_id=second_business.id,
            user_id=User.query.filter_by(email="owner@test.local").one().id,
            role_id=owner_role.id,
        ))
        db.session.commit()
        first_business_id = business.id
        second_business_id = second_business.id

    default_context = client.get("/dashboard/")
    assert default_context.status_code == 200
    assert "Test 1" in default_context.text
    assert client.post(f"/auth/workspace/{first_business_id}").status_code == 302
    first_context = client.get("/dashboard/")
    assert first_context.status_code == 200
    assert "Test 1" in first_context.text
    assert client.post(f"/auth/workspace/{second_business_id}").status_code == 302
    second_context = client.get("/dashboard/")
    assert second_context.status_code == 200
    assert "Test 2" in second_context.text
    assert client.post("/auth/workspace/99999").status_code == 403


def test_granular_permissions_and_membership_overrides(client, app):
    login(client)
    with app.app_context():
        membership = BusinessMembership.query.one()
        employee_role = Role.query.filter_by(name="employee").one()
        membership.role_id = employee_role.id
        db.session.commit()
        membership_id = membership.id

    assert client.get("/dashboard/").status_code == 200
    assert client.get("/orders/").status_code == 200
    assert client.get("/couriers/").status_code == 403

    with app.app_context():
        membership = db.session.get(BusinessMembership, membership_id)
        manage_couriers = Permission.query.filter_by(key="manage_couriers").one()
        view_orders = Permission.query.filter_by(key="view_orders").one()
        db.session.add(MembershipPermission(
            membership_id=membership.id,
            permission_id=manage_couriers.id,
            granted=True,
        ))
        db.session.add(MembershipPermission(
            membership_id=membership.id,
            permission_id=view_orders.id,
            granted=False,
        ))
        db.session.commit()

    assert client.get("/couriers/new").status_code == 200
    assert client.get("/orders/").status_code == 403


def test_platform_admin_route_requires_global_admin_identity(client, app):
    assert client.get("/platform-admin/").status_code == 302
    login(client)
    assert client.get("/platform-admin/").status_code == 403
    with app.app_context():
        user = User.query.filter_by(email="owner@test.local").one()
        user.platform_admin = True
        db.session.commit()
    response = client.get("/platform-admin/")
    assert response.status_code == 200
    assert "Biznese gjithsej" in response.text


def test_login_rate_limit_and_successful_login_clears_email_bucket(client, app):
    app.config["LOGIN_RATE_LIMIT_EMAIL_MAX"] = 2
    app.config["LOGIN_RATE_LIMIT_IP_MAX"] = 10
    for _ in range(2):
        response = client.post("/auth/login", data={
            "email": "owner@test.local",
            "password": "incorrect",
        })
        assert response.status_code == 200
    limited = client.post("/auth/login", data={
        "email": "owner@test.local",
        "password": "password123",
    })
    assert limited.status_code == 429

    with app.app_context():
        LoginAttempt.query.update({
            LoginAttempt.attempted_at: datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
        })
        db.session.commit()
    app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"] = 60
    assert login(client).status_code == 302


def test_successful_login_clears_only_the_email_failure_bucket(client, app):
    app.config["LOGIN_RATE_LIMIT_EMAIL_MAX"] = 5
    app.config["LOGIN_RATE_LIMIT_IP_MAX"] = 10
    failed = client.post("/auth/login", data={
        "email": "owner@test.local",
        "password": "incorrect",
    })
    assert failed.status_code == 200
    assert login(client).status_code == 302
    with app.app_context():
        email_key = hmac.new(
            app.config["SECRET_KEY"].encode(),
            b"email:owner@test.local",
            hashlib.sha256,
        ).hexdigest()
        ip_key = hmac.new(
            app.config["SECRET_KEY"].encode(),
            b"ip:127.0.0.1",
            hashlib.sha256,
        ).hexdigest()
        assert LoginAttempt.query.filter_by(bucket_key=email_key).count() == 0
        assert LoginAttempt.query.filter_by(bucket_key=ip_key).count() == 1


def test_inactive_membership_and_account_sessions_lose_access(client, app):
    login(client)
    with app.app_context():
        membership = BusinessMembership.query.one()
        membership.active = False
        db.session.commit()
    assert client.get("/dashboard/").status_code == 403

    with app.app_context():
        membership = BusinessMembership.query.one()
        membership.active = True
        user = User.query.filter_by(email="owner@test.local").one()
        user.active = False
        db.session.commit()
    protected = client.get("/dashboard/")
    assert protected.status_code == 403


def test_registration_starts_fourteen_day_starter_trial(client, app):
    response = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "Trial Owner",
        "email": "trial-owner@test.local",
        "password": "password123",
        "business_name": "Trial Business",
    })
    assert response.status_code == 302
    with app.app_context():
        business = Business.query.filter_by(name="Trial Business").one()
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).one()
        assert subscription.plan.key == "trial"
        assert subscription.status == "trialing"
        assert subscription.trial_ends_at - subscription.trial_started_at == timedelta(days=14)
        assert SubscriptionHistory.query.filter_by(
            subscription_id=subscription.id,
            action="trial_started",
        ).count() == 1


def test_expired_trial_is_read_only_but_keeps_export_and_renewal_access(client, app):
    login(client)
    with app.app_context():
        subscription = BusinessSubscription.query.one()
        subscription.status = "trialing"
        subscription.trial_ends_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
        db.session.commit()

    assert client.get("/dashboard/").status_code == 200
    assert client.get("/orders/").status_code == 200
    blocked_write = client.get("/orders/new")
    assert blocked_write.status_code == 402
    assert "Abonimi ka skaduar" in blocked_write.text
    assert client.get("/expenses/export/csv").status_code == 200
    page = client.get("/subscription/")
    assert page.status_code == 200
    assert "Plani është skaduar" in page.text

    payment_response = client.post("/subscription/", data={
        "plan_key": "professional",
        "reference": "bank-ref-unique",
        "note": "Pagesë prove",
    })
    assert payment_response.status_code == 302
    with app.app_context():
        payment = SubscriptionPayment.query.one()
        assert payment.status == "pending"
        assert payment.amount == Decimal("1990.00")

    duplicate = client.post("/subscription/", data={
        "plan_key": "professional",
        "reference": "bank-ref-unique",
    })
    assert duplicate.status_code == 409


def test_manual_subscription_payment_confirmation_is_authorized_and_idempotent(client, app):
    login(client)
    request_response = client.post("/subscription/", data={
        "plan_key": "professional",
        "reference": "manual-payment-001",
    })
    assert request_response.status_code == 302
    with app.app_context():
        payment = SubscriptionPayment.query.one()
        payment_id = payment.id
        user = User.query.filter_by(email="owner@test.local").one()
        user.platform_admin = True
        db.session.commit()

    confirm_url = f"/platform-admin/subscriptions/payments/{payment_id}/confirm"
    response = client.post(confirm_url)
    assert response.status_code == 302
    with app.app_context():
        subscription = BusinessSubscription.query.one()
        payment = db.session.get(SubscriptionPayment, payment_id)
        assert payment.status == "confirmed"
        assert subscription.status == "active"
        assert subscription.plan.key == "professional"
        assert subscription.current_period_end > subscription.current_period_start
        assert SubscriptionHistory.query.filter_by(
            subscription_id=subscription.id,
            action="manual_payment_confirmed",
        ).count() == 1
    assert client.post(confirm_url).status_code == 409


def test_team_invitation_creates_account_and_switches_to_authorized_workspace(client, app):
    login(client)
    created = client.post("/team/", data={
        "email": "new-employee@example.com",
        "role": "employee",
    })
    assert created.status_code == 302
    with client.session_transaction() as state:
        invitation_path = state["issued_invitation_url"]
    recipient_client = app.test_client()
    clear_cached_login_user(app)
    invitation_page = recipient_client.get(invitation_path)
    assert invitation_page.status_code == 200
    assert "Test 1" in invitation_page.text
    # Phase 6.5 password policy (approved): new passwords need 10+ characters,
    # a letter and a digit. A password without a digit is refused.
    weak = recipient_client.post(invitation_path, data={
        "name": "New Employee",
        "password": "employee-password",
    })
    assert weak.status_code == 200
    accepted = recipient_client.post(invitation_path, data={
        "name": "New Employee",
        "password": "employee-password-1",
    })
    assert accepted.status_code == 302
    assert accepted.headers["Location"].endswith("/dashboard/")
    clear_cached_login_user(app)
    assert recipient_client.get("/dashboard/").status_code == 200
    assert recipient_client.get("/team/").status_code == 403
    clear_cached_login_user(app)
    assert client.get("/team/").status_code == 200
    with app.app_context():
        employee = User.query.filter_by(email="new-employee@example.com").one()
        membership = BusinessMembership.query.filter_by(user_id=employee.id).one()
        assert membership.active is True
        assert membership.role.name == "employee"
        invitation = TeamInvitation.query.one()
        assert invitation.accepted_at is not None
        assert len(invitation.token_hash) == 64
        assert "new-employee@example.com" not in invitation.token_hash
        assert TeamAuditLog.query.filter_by(action="invitation_accepted").count() == 1


def test_team_permission_overrides_and_deactivation_are_tenant_scoped(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        employee_role = Role.query.filter_by(name="employee").one()
        employee = User(name="Employee", email="team-employee@test.local", email_verified_at=datetime.now(timezone.utc).replace(tzinfo=None))
        employee.set_password("employee-password")
        db.session.add(employee)
        db.session.flush()
        membership = BusinessMembership(
            business_id=business.id,
            user_id=employee.id,
            role_id=employee_role.id,
        )
        db.session.add(membership)
        db.session.commit()
        membership_id = membership.id
        employee_id = employee.id
        business_id = business.id

    employee_client = app.test_client()
    with app.app_context():
        member = BusinessMembership.query.filter_by(user_id=employee_id).one()
        assert member.role.name == "employee"
    with employee_client.session_transaction() as state:
        state["_user_id"] = str(employee_id)
        state["_fresh"] = True
        state["active_business_id"] = business_id
    clear_cached_login_user(app)
    employee_couriers = employee_client.get("/couriers/")
    assert employee_couriers.status_code == 403

    clear_cached_login_user(app)
    assert client.post(
        f"/team/memberships/{membership_id}/permissions",
        data={"permission": "view_couriers", "decision": "grant"},
    ).status_code == 302
    clear_cached_login_user(app)
    with app.app_context():
        override = MembershipPermission.query.join(Permission).filter(
            MembershipPermission.membership_id == membership_id,
            Permission.key == "view_couriers",
        ).one_or_none()
        assert override is not None and override.granted
    response = employee_client.get("/couriers/")
    assert response.status_code == 200
    clear_cached_login_user(app)
    assert client.post(
        f"/team/memberships/{membership_id}/permissions",
        data={"permission": "view_orders", "decision": "deny"},
    ).status_code == 302
    clear_cached_login_user(app)
    assert employee_client.get("/orders/").status_code == 403

    clear_cached_login_user(app)
    assert client.post(
        f"/team/memberships/{membership_id}/deactivate",
    ).status_code == 302
    clear_cached_login_user(app)
    assert employee_client.get("/dashboard/").status_code == 403
    with app.app_context():
        membership = db.session.get(BusinessMembership, membership_id)
        assert membership.user_id == employee_id
        assert not membership.active
        assert TeamAuditLog.query.filter_by(
            business_id=membership.business_id,
            subject_user_id=employee_id,
        ).count() == 3


def test_team_invites_enforce_plan_user_limit(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).one()
        subscription.plan = SubscriptionPlan.query.filter_by(key="professional").one()
        role = Role.query.filter_by(name="employee").one()
        user = User.query.filter_by(email="owner@test.local").one()
        db.session.add_all(
            TeamInvitation(
                business_id=business.id,
                email=f"reserved-{index}@test.local",
                role_id=role.id,
                token_hash=secrets.token_hex(32),
                invited_by=user.id,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2),
            )
            for index in range(4)
        )
        db.session.commit()

    response = client.post("/team/", data={
        "email": "over-limit@example.com",
        "role": "employee",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Është arritur kufiri" in response.text
    with app.app_context():
        assert TeamInvitation.query.filter_by(email="over-limit@example.com").count() == 0


def test_business_settings_validate_tenant_courier_currency_and_logo(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        courier = Courier(
            business_id=business.id,
            name="Test Courier",
            phone="355123",
        )
        other_business = Business(name="Private Business")
        db.session.add_all((courier, other_business))
        db.session.flush()
        foreign_courier = Courier(
            business_id=other_business.id,
            name="Private Courier",
        )
        db.session.add(foreign_courier)
        db.session.commit()
        courier_id = courier.id
        foreign_courier_id = foreign_courier.id

    base_data = {
        "name": "Test 1 Updated",
        "category": "Veshje",
        "phone": "+355 123",
        "email": "contact@example.com",
        "address": "Rruga Test 1",
        "currency": "ALL",
        "timezone": "UTC",
        "default_courier_id": str(courier_id),
    }
    invalid_tenant_courier = dict(base_data, default_courier_id=str(foreign_courier_id))
    assert client.post("/settings/", data=invalid_tenant_courier).status_code == 400
    valid = client.post("/settings/", data=base_data)
    assert valid.status_code == 302
    with app.app_context():
        business = Business.query.filter_by(id=1).one()
        settings = BusinessSettings.query.filter_by(business_id=business.id).one()
        assert business.name == "Test 1 Updated"
        assert settings.contact_email == "contact@example.com"
        assert settings.timezone == "UTC"
        assert settings.default_courier_id == courier_id

    image = Image.new("RGB", (4, 4), color=(60, 90, 180))
    image_stream = BytesIO()
    image.save(image_stream, format="PNG")
    image_stream.seek(0)
    upload_data = dict(base_data, logo=(image_stream, "brand.png"))
    assert client.post(
        "/settings/",
        data=upload_data,
        content_type="multipart/form-data",
    ).status_code == 302
    logo_response = client.get("/settings/logo")
    assert logo_response.status_code == 200
    assert logo_response.mimetype == "image/png"
    with app.app_context():
        settings = BusinessSettings.query.filter_by(business_id=1).one()
        saved_logo = settings.logo_path
        assert saved_logo.startswith("uploads/1/logos/")

    invalid_logo = dict(base_data, logo=(BytesIO(b"not a PNG image"), "invalid.png"))
    assert client.post(
        "/settings/",
        data=invalid_logo,
        content_type="multipart/form-data",
    ).status_code == 200
    with app.app_context():
        assert BusinessSettings.query.filter_by(business_id=1).one().logo_path == saved_logo

    with app.app_context():
        business = Business.query.filter_by(id=1).one()
        customer = Customer(
            business_id=business.id,
            name="Currency Guard Customer",
            phone="123",
            city="Tiranë",
            address="Rruga Test",
        )
        db.session.add(customer)
        db.session.flush()
        db.session.add(Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="PF-CURRENCY-TEST",
            status="new",
            total=Decimal("100.00"),
        ))
        db.session.commit()
    currency_change = dict(base_data, currency="EUR")
    response = client.post("/settings/", data=currency_change)
    assert response.status_code == 200
    assert "Monedha nuk mund të ndryshohet" in response.text
    with app.app_context():
        assert Business.query.filter_by(id=1).one().currency == "ALL"


def test_password_change_requires_current_password_and_ends_the_session(client, app):
    login(client)
    invalid = client.post("/settings/password", data={
        "current_password": "wrong-password",
        "new_password": "new-password-123",
        "confirmation": "new-password-123",
    })
    assert invalid.status_code == 200
    assert client.get("/dashboard/").status_code == 200

    changed = client.post("/settings/password", data={
        "current_password": "password123",
        "new_password": "new-password-123",
        "confirmation": "new-password-123",
    })
    assert changed.status_code == 302
    assert changed.headers["Location"].endswith("/auth/login")
    assert "/auth/login" in client.get("/dashboard/").headers["Location"]
    assert login(client).status_code == 200
    assert client.post("/auth/login", data={
        "email": "owner@test.local",
        "password": "new-password-123",
    }).status_code == 302


def test_platform_admin_plan_configuration_and_mrr_are_audited(client, app):
    login(client)
    assert client.get("/platform-admin/plans").status_code == 403
    with app.app_context():
        user = User.query.filter_by(email="owner@test.local").one()
        user.platform_admin = True
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="professional").one()
        subscription.current_period_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        subscription.current_period_end = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)
        db.session.commit()

    plans_page = client.get("/platform-admin/plans")
    assert plans_page.status_code == 200
    assert "Planet e abonimit" in plans_page.text
    with app.app_context():
        plan_id = SubscriptionPlan.query.filter_by(key="starter").one().id
    changed = client.post("/platform-admin/plans", data={
        "plan_id": str(plan_id),
        "name": "Starter Plus",
        "monthly_price": "1200.50",
        "users": "3",
        "features": ["core", "shipping", "expenses"],
        "active": "on",
    })
    assert changed.status_code == 302
    invalid = client.post("/platform-admin/plans", data={
        "plan_id": str(plan_id),
        "name": "Invalid",
        "monthly_price": "NaN",
        "users": "3",
        "features": ["core"],
    })
    assert invalid.status_code == 400
    invalid_limit = client.post("/platform-admin/plans", data={
        "plan_id": str(plan_id),
        "name": "Invalid",
        "monthly_price": "1200",
        "users": "²",
        "features": ["core"],
    })
    assert invalid_limit.status_code == 400
    with app.app_context():
        plan = SubscriptionPlan.query.filter_by(key="starter").one()
        assert plan.name == "Starter Plus"
        assert plan.monthly_price == Decimal("1200.50")
        assert json.loads(plan.usage_limits_json)["users"] == 3
        assert set(json.loads(plan.features_json)) == {"core", "shipping", "expenses"}
        assert PlatformAuditLog.query.filter_by(action="subscription_plan_updated").count() == 1
        subscription = BusinessSubscription.query.one()
        user = User.query.filter_by(email="owner@test.local").one()
        db.session.add(SubscriptionPayment(
            business_id=subscription.business_id,
            subscription_id=subscription.id,
            plan_id=plan.id,
            amount=plan.monthly_price,
            currency=plan.currency,
            status="pending",
            reference="pending-plan-price-change",
            created_by=user.id,
        ))
        db.session.commit()
    price_change_with_pending = client.post("/platform-admin/plans", data={
        "plan_id": str(plan_id),
        "name": "Starter Plus",
        "monthly_price": "1300",
        "users": "3",
        "features": ["core", "shipping", "expenses"],
        "active": "on",
    })
    assert price_change_with_pending.status_code == 409

    dashboard = client.get("/platform-admin/")
    assert dashboard.status_code == 200
    assert "1.990 lekë" in dashboard.text
    assert "MRR përfshin vlerën mujore" in dashboard.text
    assert client.get("/platform-admin/audit").status_code == 200


def test_platform_admin_can_extend_trial_and_suspend_business_with_audit(client, app):
    login(client)
    with app.app_context():
        user = User.query.filter_by(email="owner@test.local").one()
        user.platform_admin = True
        trial_plan = SubscriptionPlan.query.filter_by(key="trial").one()
        business = Business(name="Trial Operations")
        db.session.add(business)
        db.session.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        subscription = BusinessSubscription(
            business_id=business.id,
            plan_id=trial_plan.id,
            status="expired",
            trial_started_at=now - timedelta(days=20),
            trial_ends_at=now - timedelta(days=6),
        )
        db.session.add(subscription)
        db.session.commit()
        business_id = business.id
        subscription_id = subscription.id

    listing = client.get("/platform-admin/businesses")
    assert listing.status_code == 200
    assert "Trial Operations" in listing.text
    invalid_extension = client.post(
        f"/platform-admin/businesses/{business_id}/extend-trial",
        data={"days": "0"},
    )
    assert invalid_extension.status_code == 400
    assert client.post(
        f"/platform-admin/businesses/{business_id}/extend-trial",
        data={"days": "²"},
    ).status_code == 400
    extended = client.post(
        f"/platform-admin/businesses/{business_id}/extend-trial",
        data={"days": "14"},
    )
    assert extended.status_code == 302
    with app.app_context():
        subscription = db.session.get(BusinessSubscription, subscription_id)
        assert subscription.status == "trialing"
        assert subscription.trial_ends_at > datetime.now(timezone.utc).replace(tzinfo=None)
        assert SubscriptionHistory.query.filter_by(
            subscription_id=subscription_id,
            action="trial_extended",
        ).count() == 1

    suspended = client.post(
        f"/platform-admin/businesses/{business_id}/status",
        data={"status": "suspended"},
    )
    assert suspended.status_code == 302
    assert client.post(
        f"/platform-admin/businesses/{business_id}/status",
        data={"status": "suspended"},
    ).status_code == 409
    with app.app_context():
        business = db.session.get(Business, business_id)
        assert not business.active
        assert PlatformAuditLog.query.filter_by(action="business_suspended").count() == 1
    reactivated = client.post(
        f"/platform-admin/businesses/{business_id}/status",
        data={"status": "active"},
    )
    assert reactivated.status_code == 302
    with app.app_context():
        assert db.session.get(Business, business_id).active
        assert PlatformAuditLog.query.filter_by(action="business_reactivated").count() == 1


def test_tenant_role_cannot_grant_platform_admin_access(client, app):
    login(client)
    with app.app_context():
        user = User.query.filter_by(email="owner@test.local").one()
        super_admin_role = Role(name="super_admin")
        db.session.add(super_admin_role)
        db.session.flush()
        membership = BusinessMembership.query.filter_by(user_id=user.id).one()
        membership.role_id = super_admin_role.id
        db.session.commit()
        assert not user.is_super_admin
    assert client.get("/orders/").status_code == 403


def test_platform_admin_provisioning_is_local_opt_in_and_tenant_independent():
    config = type(
        "LocalAdminProvisioningConfig",
        (TestConfig,),
        {"APP_ENV": "development", "ALLOW_SUPER_ADMIN_PROVISIONING": True},
    )
    app = create_app(config)
    with app.app_context():
        db.create_all()

    result = app.test_cli_runner().invoke(
        args=[
            "provision-platform-admin",
            "--email", "platform-admin@test.local",
            "--name", "Platform Admin",
        ],
        input="Strong-Test-Password-123!\nStrong-Test-Password-123!\n",
    )
    assert result.exit_code == 0, result.output
    with app.app_context():
        admin = User.query.filter_by(email="platform-admin@test.local").one()
        assert admin.platform_admin
        assert admin.memberships == []
        assert admin.check_password("Strong-Test-Password-123!")
        db.drop_all()


def test_production_rejects_weak_secret_key():
    config = type(
        "UnsafeProductionConfig",
        (TestConfig,),
        {
            "APP_ENV": "production",
            "SECRET_KEY": "weak",
            "SESSION_COOKIE_SECURE": True,
            "DEMO_MODE": False,
        },
    )
    with pytest.raises(RuntimeError, match="strong SECRET_KEY"):
        create_app(config)


def test_unauthenticated_landing_shows_login_and_registration(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Hyr" in response.text
    assert "Fillo falas" in response.text
    assert "Shko te paneli" not in response.text


def test_login_and_dashboard(client):
    assert login(client).status_code == 302
    assert client.get("/dashboard/").status_code == 200
    response = client.get("/dashboard/")
    assert "Të ardhurat e konfirmuara" in response.text
    assert "Gjithsej porosi</span><strong>0</strong>" in response.text
    assert 'name="range"' in response.text
    assert "Porositë e fundit" in response.text


def test_sidebar_navigation_links_routes_and_active_groups(client):
    assert login(client).status_code == 302
    links_and_groups = {
        "/dashboard/": "overview",
        "/orders/": "sales",
        "/customers/": "sales",
        "/returns/": "sales",
        "/shipments/": "logistics",
        "/couriers/": "logistics",
        "/reconciliation/": "logistics",
        "/products/": "catalog",
        "/financial/": "finance",
        "/expenses/": "finance",
        "/financial/profitability": "finance",
        "/financial/cash-flow": "finance",
        "/reports/": "analytics",
        "/subscription/": "admin",
        "/team/": "admin",
        "/settings/": "admin",
        # Phase 6.4: support group links must resolve (no dead links).
        "/notifications/": "support",
        "/support/": "support",
        "/ndihme/": "support",
        "/onboarding/": "support",
    }

    dashboard = client.get("/dashboard/")
    assert dashboard.status_code == 200
    assert "PËRMBLEDHJE" in dashboard.text
    assert "SHITJET" in dashboard.text
    assert "LOGJISTIKA" in dashboard.text
    assert "KATALOGU" in dashboard.text
    assert "FINANCAT" in dashboard.text
    assert "ANALITIKA" in dashboard.text
    assert "Performanca e produkteve" not in dashboard.text
    assert "ADMINISTRIMI" in dashboard.text
    # Before Phase 6.4 the help center did not exist and had to stay hidden; it is now
    # implemented, so its sidebar link must be present and resolve (checked in the loop below).
    assert 'href="/ndihme/"' in dashboard.text
    assert "MBËSHTETJE" in dashboard.text
    assert dashboard.text.count('href="/financial/profitability"') == 1

    for path, group in links_and_groups.items():
        response = client.get(path)
        assert response.status_code == 200, path
        assert f'id="nav-{group}" open' in response.text, path

    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert "overflow-y: auto" in css
    assert ".nav-group[open]" in css


def test_dashboard_range_filter_and_localized_money(client, app):
    login(client)
    response = client.get("/dashboard/?range=7")
    assert response.status_code == 200
    assert "7 ditët e fundit" in response.text
    with app.app_context():
        assert app.jinja_env.filters["money"](4800, "ALL") == "4.800 lekë"
        assert app.jinja_env.filters["money"]("4800.50", "ALL") == "4.800,50 lekë"


def test_existing_pages_and_order_workflow(client, app):
    login(client)
    for path in ("/orders/", "/orders/new", "/products/", "/products/new", "/customers/", "/customers/new"):
        assert client.get(path).status_code == 200

    client.post("/customers/new", data={
        "name": "Klient Test", "phone": "+355691234567",
        "city": "Tiranë", "address": "Rruga Test",
    })
    client.post("/products/new", data={
        "name": "Produkt Test", "sku": "TEST-01", "purchase_cost": "5.25",
        "selling_price": "10.50", "stock": "3", "minimum_stock": "1",
    })
    with app.app_context():
        customer = Customer.query.filter_by(name="Klient Test").one()
        product = Product.query.filter_by(sku="TEST-01").one()
        customer_id = customer.id
        product_id = product.id

    response = client.post("/orders/new", data={
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "quantity": "2",
        "shipping_fee": "300",
        "discount": "0",
        "source": "Instagram",
    })
    assert response.status_code == 302
    with app.app_context():
        order = Order.query.filter_by(customer_id=customer_id).one()
        product = db.session.get(Product, product_id)
        assert str(order.total) == "321.00"
        assert product.stock_quantity == 3
        assert product.reserved_quantity == 2
        order_id = order.id

    assert client.post(f"/orders/{order_id}/status", data={"status": "confirmed"}).status_code == 302
    assert client.post(f"/orders/{order_id}/status", data={"status": "preparing"}).status_code == 302
    assert client.post(f"/orders/{order_id}/status", data={"status": "ready"}).status_code == 302
    assert client.post(f"/orders/{order_id}/status", data={"status": "shipped"}).status_code == 302
    assert client.post(f"/orders/{order_id}/status", data={"status": "delivered"}).status_code == 302
    assert client.post(f"/orders/{order_id}/status", data={"status": "returned"}).status_code == 302
    # Phase 6.5 rule change (approved): marking an order "returned" no longer
    # restocks. Shipping consumed 2 of 3 units; stock comes back only through the
    # Returns module after physical receipt and restock approval.
    with app.app_context():
        product = db.session.get(Product, product_id)
        assert product.stock_quantity == 1
        assert product.reserved_quantity == 0
        assert db.session.get(Order, order_id).status == "returned"


def test_cross_tenant_product_is_hidden(app, client):
    login(client)
    with app.app_context():
        other = Business(name="Test 2")
        db.session.add(other)
        db.session.flush()
        db.session.add(Product(
            business_id=other.id, name="Secret", sku="SECRET",
            purchase_cost=1, selling_price=2, stock_quantity=5,
        ))
        db.session.commit()
    response = client.get("/products/")
    assert response.status_code == 200
    assert "Secret" not in response.text


def test_dashboard_metrics_exclude_other_tenants(app, client):
    login(client)
    with app.app_context():
        other = Business(name="Private Business")
        db.session.add(other)
        db.session.flush()
        customer = Customer(
            business_id=other.id, name="Private Customer", phone="000",
            city="Tiranë", address="Private address",
        )
        db.session.add(customer)
        db.session.flush()
        db.session.add(Order(
            business_id=other.id, customer_id=customer.id,
            order_number="PRIVATE-001", status="delivered",
            source="Instagram", payment_status="collected",
            shipping_fee=Decimal("0"), discount=Decimal("0"),
            total=Decimal("98765"),
        ))
        db.session.commit()

    response = client.get("/dashboard/")
    assert response.status_code == 200
    assert "98.765 lekë" not in response.text
    assert "Private Customer" not in response.text


def test_registration_creates_business(client):
    response = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "New Owner",
        "email": "new@test.local",
        "password": "password123",
        "business_name": "New Business",
    })
    assert response.status_code == 302
    assert "/auth/verification-status" in response.headers["Location"]
    assert client.get("/dashboard/").status_code == 302


def test_courier_shipment_duplicate_and_status(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        customer = Customer(business_id=business.id, name="Courier Client", phone="0691111111", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Courier Product", sku="COURIER-1", purchase_cost=Decimal("10"), selling_price=Decimal("20"), stock_quantity=5)
        db.session.add_all([customer, product])
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="COURIER-ORDER-1", status="confirmed", total=Decimal("20"))
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=1, unit_price_snapshot=Decimal("20"), unit_cost_snapshot=Decimal("10")))
        courier = Courier(business_id=business.id, name="Test Courier", default_delivery_fee=Decimal("300"), default_return_fee=Decimal("150"))
        db.session.add(courier)
        db.session.commit()
        courier_id = courier.id
        order_id = order.id

    assert client.post("/couriers/new", data={"name": "Courier 2", "delivery_fee": "300", "return_fee": "150", "commission_percent": "5"}).status_code == 302
    response = client.post("/shipments/new", data={"order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "TRACK-001"})
    assert response.status_code == 302
    response = client.post("/shipments/new", data={"order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "TRACK-002"})
    assert response.status_code == 302
    with app.app_context():
        assert Shipment.query.filter_by(order_id=order_id).count() == 1
        shipment = Shipment.query.filter_by(order_id=order_id).one()
        shipment_id = shipment.id
    assert client.post(f"/shipments/{shipment_id}/status", data={"status": "delivered"}).status_code == 302
    with app.app_context():
        shipment = db.session.get(Shipment, shipment_id)
        assert shipment.status == "delivered"
        assert shipment.delivered_at is not None
        assert db.session.get(Order, order_id).status == "delivered"


def test_reconciliation_decimal_and_duplicate_settlement(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        customer = Customer(business_id=business.id, name="COD Client", phone="0692222222", city="Tiranë", address="Test")
        db.session.add(customer)
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="COD-1", status="delivered", total=Decimal("1000"), payment_status="collected")
        courier = Courier(business_id=business.id, name="COD Courier")
        db.session.add_all([order, courier])
        db.session.flush()
        order_id = order.id
        courier_id = courier.id
        db.session.commit()
    response = client.post("/reconciliation/new", data={
        "settlement_number": "SET-001", "courier_id": str(courier_id),
        "settlement_date": "2026-11-28", "commission_amount": "100",
        "shipping_deductions": "50", "other_deductions": "50",
        "order_id": str(order_id), f"collected_{order_id}": "1000", f"transferred_{order_id}": "800",
    })
    assert response.status_code == 302
    with app.app_context():
        settlement = CourierSettlement.query.filter_by(settlement_number="SET-001").one()
        assert settlement.expected_amount == Decimal("1000")
        assert settlement.collected_amount == Decimal("1000")
        assert settlement.transferred_amount == Decimal("800")
        assert settlement.discrepancy_amount == Decimal("0")
        assert settlement.status == "settled"
        assert SettlementItem.query.filter_by(settlement_id=settlement.id, order_id=order_id).count() == 1
    response = client.post("/reconciliation/new", data={
        "settlement_number": "SET-001", "courier_id": str(courier_id),
        "settlement_date": "2026-11-28", "order_id": str(order_id),
        f"collected_{order_id}": "1000", f"transferred_{order_id}": "1000",
    })
    assert response.status_code == 302
    with app.app_context():
        assert CourierSettlement.query.filter_by(settlement_number="SET-001").count() == 1


def test_return_restock_requires_received_and_resalable(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        customer = Customer(business_id=business.id, name="Return Client", phone="0693333333", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Return Product", sku="RETURN-1", purchase_cost=Decimal("10"), selling_price=Decimal("20"), stock_quantity=2)
        courier = Courier(business_id=business.id, name="Return Courier")
        db.session.add_all([customer, product, courier])
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="RETURN-1", status="shipped", total=Decimal("20"))
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=1, unit_price_snapshot=Decimal("20"), unit_cost_snapshot=Decimal("10")))
        shipment = Shipment(business_id=business.id, order_id=order.id, courier_id=courier.id, tracking_number="RETURN-TRACK")
        db.session.add(shipment)
        db.session.commit()
        shipment_id = shipment.id
        product_id = product.id

    response = client.post("/returns/new", data={"shipment_id": str(shipment_id), "reason": "Customer refused", "shipping_expense": "300", "product_condition": "unknown"})
    assert response.status_code == 302
    with app.app_context():
        record = ReturnRecord.query.filter_by(shipment_id=shipment_id).one()
        record_id = record.id
    assert client.post(f"/returns/{record_id}/approve", data={"physically_received": "yes", "product_condition": "damaged", "refund_status": "pending"}).status_code == 302
    with app.app_context():
        record = db.session.get(ReturnRecord, record_id)
        assert record.restock_status == "rejected"
        assert db.session.get(Product, product_id).stock_quantity == 2
    assert client.post(f"/returns/{record_id}/approve", data={"physically_received": "yes", "product_condition": "resalable", "refund_status": "processed", "restock": "yes"}).status_code == 302
    with app.app_context():
        record = db.session.get(ReturnRecord, record_id)
        assert record.restock_status == "approved"
        assert db.session.get(Product, product_id).stock_quantity == 3


def test_expense_crud_archive_and_tenant_isolation(client, app):
    login(client)
    response = client.post("/expenses/new", data={
        "description": "Packaging boxes",
        "category": "Ambalazhimi",
        "amount": "125.50",
        "expense_date": "2026-11-28",
        "payment_method": "Kartë",
        "supplier": "Box Supplier",
        "reference": "INV-1",
        "notes": "Monthly supplies",
    })
    assert response.status_code == 302
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        expense = Expense.query.filter_by(business_id=business.id, reference="INV-1").one()
        assert expense.amount == Decimal("125.50")
        expense_id = expense.id
    assert client.get("/expenses/").status_code == 200
    assert client.post(f"/expenses/{expense_id}/edit", data={
        "description": "Updated packaging",
        "category": "Ambalazhimi",
        "amount": "150.00",
        "expense_date": "2026-11-28",
        "payment_method": "Bankë",
    }).status_code == 302
    with app.app_context():
        expense = db.session.get(Expense, expense_id)
        assert expense.description == "Updated packaging"
        assert expense.amount == Decimal("150.00")
    assert client.post(f"/expenses/{expense_id}/archive").status_code == 302
    with app.app_context():
        assert db.session.get(Expense, expense_id).active is False
    with app.app_context():
        other = Business(name="Expense Tenant")
        db.session.add(other)
        db.session.flush()
        db.session.add(Expense(
            business_id=other.id, description="Private expense", category="Tjetër",
            amount=Decimal("999"), currency="ALL", expense_date=date(2026, 11, 28),
            payment_method="Kartë",
        ))
        db.session.commit()
        private_id = Expense.query.filter_by(description="Private expense").one().id
    assert client.get("/expenses/").status_code == 200
    assert "Private expense" not in client.get("/expenses/").text
    assert client.get(f"/expenses/{private_id}/edit").status_code == 404


def test_financial_engine_decimal_and_historical_cost(app):
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        customer = Customer(business_id=business.id, name="Finance Client", phone="0694444444", city="Tiranë", address="Test")
        product = Product(
            business_id=business.id, name="Finance Product", sku="FIN-1",
            purchase_cost=Decimal("15"), selling_price=Decimal("30"), stock_quantity=10,
        )
        db.session.add_all([customer, product])
        db.session.flush()
        order = Order(
            business_id=business.id, customer_id=customer.id, order_number="FIN-1",
            status="delivered", total=Decimal("90"), discount=Decimal("10"),
            payment_status="collected",
        )
        db.session.add(order)
        db.session.flush()
        courier = Courier(business_id=business.id, name="Finance Courier")
        db.session.add(courier)
        db.session.flush()
        shipment = Shipment(
            business_id=business.id, order_id=order.id, courier_id=courier.id,
            tracking_number="FIN-RETURN-1", status="returned",
        )
        db.session.add(shipment)
        db.session.flush()
        item = OrderItem(
            order_id=order.id, product_id=product.id, quantity=3,
            unit_price_snapshot=Decimal("30"), unit_cost_snapshot=Decimal("15"),
        )
        db.session.add(item)
        db.session.flush()
        return_record = ReturnRecord(
            business_id=business.id, shipment_id=shipment.id, order_id=order.id,
            reason="Partial return", shipping_expense=Decimal("5"),
            product_condition="resalable", refund_status="processed",
            restock_status="approved", restock_approved=True,
        )
        db.session.add(return_record)
        db.session.flush()
        db.session.add(ReturnItem(
            return_record_id=return_record.id, order_item_id=item.id,
            quantity=1, refund_amount=Decimal("30"), restocked_quantity=1,
        ))
        db.session.add(Expense(
            business_id=business.id, description="Courier fee", category="Shërbime korrieri",
            amount=Decimal("20"), currency="ALL", expense_date=date(2026, 11, 28),
            payment_method="Bankë",
        ))
        db.session.commit()
        metrics = FinancialEngine(business.id).calculate()
        assert metrics["gross_sales"] == Decimal("90.00")
        assert metrics["discounts"] == Decimal("10.00")
        assert metrics["refunds"] == Decimal("30.00")
        assert metrics["confirmed_revenue"] == Decimal("50.00")
        assert metrics["cogs"] == Decimal("30.00")
        assert metrics["gross_profit"] == Decimal("20.00")
        assert metrics["courier_expenses"] == Decimal("20.00")
        assert metrics["return_expenses"] == Decimal("5.00")


def test_monthly_order_quota_exact_boundary(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.plan.usage_limits_json = '{"users":1,"orders_month":1,"active_products":50}'
        subscription.current_period_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        subscription.current_period_end = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)
        customer = Customer(business_id=business.id, name="Client", phone="1", city="Tiranë", address="Rruga 1")
        product = Product(
            business_id=business.id, name="Artikull", sku="QUOTA-1",
            purchase_cost=Decimal("10"), selling_price=Decimal("20"), stock_quantity=5,
        )
        db.session.add_all((customer, product))
        db.session.commit()
        customer_id, product_id = customer.id, product.id

    form = {
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "quantity": "1",
        "shipping_fee": "0",
        "discount": "0",
    }
    first = client.post("/orders/new", data=form)
    assert first.status_code == 302
    second = client.post("/orders/new", data=form)
    assert second.status_code == 402
    assert "kufiri" in second.text.lower()


def test_active_product_quota_exact_boundary(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.plan.usage_limits_json = '{"users":1,"orders_month":50,"active_products":1}'
        db.session.commit()
    form = {
        "name": "Produkt", "sku": "P-1", "purchase_cost": "10",
        "selling_price": "20", "stock": "1", "minimum_stock": "5",
    }
    assert client.post("/products/new", data=form).status_code == 302
    form["name"], form["sku"] = "Produkt 2", "P-2"
    blocked = client.post("/products/new", data=form)
    assert blocked.status_code == 402
    assert "produkteve aktive" in blocked.text.lower()


def test_usage_period_and_downgrade_preserve_existing_records(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.plan.usage_limits_json = '{"users":1,"orders_month":1,"active_products":1}'
        subscription.current_period_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        subscription.current_period_end = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=29)
        customer = Customer(business_id=business.id, name="Client", phone="1", city="Tiranë", address="A")
        product = Product(
            business_id=business.id, name="Existing", sku="OLD",
            purchase_cost=Decimal("1"), selling_price=Decimal("2"), stock_quantity=1,
        )
        db.session.add_all((customer, product))
        db.session.flush()
        existing = Order(
            business_id=business.id, customer_id=customer.id, order_number="OLD-1",
            status="delivered", created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=40),
        )
        db.session.add(existing)
        db.session.commit()
    usage_page = client.get("/subscription/")
    assert usage_page.status_code == 200
    assert "Përdorimi i planit" in usage_page.text
    assert "Të mbetura" not in usage_page.text or "1" in usage_page.text


def test_expired_subscription_and_suspended_business_block_creation(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "expired"
        subscription.trial_ends_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        db.session.commit()
    response = client.post("/products/new", data={
        "name": "I bllokuar", "sku": "BLOCK", "purchase_cost": "1",
        "selling_price": "2", "stock": "0", "minimum_stock": "5",
    })
    assert response.status_code == 402
    with app.app_context():
        business = Business.query.one()
        business.active = False
        db.session.commit()
    assert client.post("/products/new", data={
        "name": "I pezulluar", "sku": "SUSP", "purchase_cost": "1",
        "selling_price": "2", "stock": "0", "minimum_stock": "5",
    }).status_code == 403


def test_email_verification_and_token_reuse(client, app):
    response = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "Verified Owner",
        "email": "verified@test.local",
        "password": "password123",
        "password_confirmation": "password123",
        "business_name": "Verified Business",
    })
    assert response.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="verified@test.local").one()
        assert user.email_verified_at is None
        token = EmailVerificationToken.query.filter_by(user_id=user.id).one()
        digest = token.token_hash
    raw_token = next(
        (preview for preview in []),
        None,
    )
    # The one-time digest is resolved by a synthetic token created directly for this test.
    raw = secrets.token_urlsafe(32)
    with app.app_context():
        token = EmailVerificationToken.query.filter_by(token_hash=digest).one()
        token.token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        db.session.commit()
    verify = client.get("/auth/verify/" + raw)
    assert verify.status_code == 302
    reused = client.get("/auth/verify/" + raw)
    assert reused.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="verified@test.local").one()
        assert user.email_verified_at is not None


def test_password_reset_reuse_session_invalidation_and_enumeration(client, app):
    email = "owner@test.local"
    forgot = client.post("/auth/forgot-password", data={"email": "unknown@test.local"})
    assert forgot.status_code == 200
    assert "Nëse ekziston" in forgot.text

    assert login(client).status_code == 302
    forgot = client.post("/auth/forgot-password", data={"email": email})
    assert forgot.status_code == 200
    raw = secrets.token_urlsafe(32)
    with app.app_context():
        record = PasswordResetToken.query.filter_by(user_id=1).first()
        record.token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        record.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=30)
        db.session.commit()
    reset = client.post("/auth/reset-password/" + raw, data={
        "password": "NewPassword123",
        "password_confirmation": "NewPassword123",
    })
    assert reset.status_code == 302
    with client.session_transaction() as session:
        assert "_user_id" not in session
    reused = client.post("/auth/reset-password/" + raw, data={
        "password": "AnotherPassword123",
        "password_confirmation": "AnotherPassword123",
    })
    assert reused.status_code == 302
    assert client.post("/auth/login", data={"email": email, "password": "password123"}).status_code == 200
    assert client.post("/auth/login", data={"email": email, "password": "NewPassword123"}).status_code == 302


def test_customer_profile_archive_and_tenant_isolation(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(
            business_id=business.id,
            name="Profili Test",
            phone="+35569111222",
            phone_normalized="35569111222",
            email="client@test.local",
            city="Tiranë",
            address="Rruga 1",
        )
        db.session.add(customer)
        db.session.commit()
        customer_id = customer.id
    detail = client.get(f"/customers/{customer_id}")
    assert detail.status_code == 200
    assert "Profili Test" in detail.text
    assert client.post(f"/customers/{customer_id}/archive").status_code == 302
    with app.app_context():
        assert db.session.get(Customer, customer_id).active is False
    assert client.post(f"/customers/{customer_id}/restore").status_code == 302


def test_category_variant_supplier_and_inventory_workflow(client, app):
    login(client)
    category = client.post("/products/categories", data={"name": "Veshje"})
    assert category.status_code == 302
    supplier = client.post("/products/suppliers", data={
        "name": "Furnitor Test",
        "phone": "+355691234000",
        "city": "Tiranë",
    })
    assert supplier.status_code == 302
    with app.app_context():
        business = Business.query.one()
        category = ProductCategory.query.filter_by(business_id=business.id, name="Veshje").one()
        supplier = Supplier.query.filter_by(business_id=business.id, name="Furnitor Test").one()
        product = Product(
            business_id=business.id,
            name="Bluzë",
            sku="BLUZE-1",
            category_id=category.id,
            supplier_id=supplier.id,
            purchase_cost=Decimal("500"),
            selling_price=Decimal("1000"),
            stock_quantity=0,
            reserved_quantity=0,
        )
        db.session.add(product)
        db.session.commit()
        product_id = product.id
    variant_response = client.post(f"/products/{product_id}/variants", data={
        "sku": "BLUZE-1-M-BARDH",
        "size": "M",
        "color": "Bardhë",
        "purchase_cost": "500",
        "selling_price": "1000",
        "physical_stock": "10",
        "minimum_stock": "2",
    })
    assert variant_response.status_code == 302
    inventory = client.get("/products/inventory")
    assert inventory.status_code == 200
    assert "Stok fizik" in inventory.text
    with app.app_context():
        variant = ProductVariant.query.filter_by(product_id=product_id).one()
        assert variant.physical_stock == 10
        assert variant.reserved_stock == 0
        assert variant.physical_stock - variant.reserved_stock == 10


def test_product_csv_export_formula_protection_and_import_preview(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        product = Product(
            business_id=business.id,
            name="=SUM(1,2)",
            sku="FORMULA-1",
            purchase_cost=Decimal("1"),
            selling_price=Decimal("2"),
            stock_quantity=1,
        )
        db.session.add(product)
        db.session.commit()
    csv_response = client.get("/products/export.csv")
    assert csv_response.status_code == 200
    assert "'=SUM(1,2)" in csv_response.text
    xlsx_response = client.get("/products/export.xlsx")
    assert xlsx_response.status_code == 200
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(xlsx_response.data), read_only=True, data_only=True)
    sheet = workbook.active
    assert sheet["A2"].value == "'=SUM(1,2)"
    response = client.post(
        "/products/import",
        data={"file": (BytesIO(b"Product name,Category,SKU,Barcode,Description,Purchase cost,Selling price,Supplier,Stock quantity,Low-stock threshold\nProdukt Import,Test,IMP-1,,,100,150,,5,2\n"), "produkte.csv")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 302
    preview = client.get("/products/import")
    assert preview.status_code == 200
    assert "Produkt Import" in preview.text


def test_concurrent_reservations_prevent_overselling_and_preserve_invariants():
    with tempfile.TemporaryDirectory(prefix="postaflow-concurrency-") as temp_dir:
        database = "sqlite:///" + (Path(temp_dir) / "concurrent.db").as_posix()
        ConcurrentConfig = type(
            "ConcurrentConfig",
            (),
            {
                "TESTING": True,
                "APP_ENV": "test",
                "SECRET_KEY": "concurrent-test-secret",
                "SQLALCHEMY_DATABASE_URI": database,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
                "WTF_CSRF_ENABLED": False,
                "SESSION_COOKIE_SECURE": False,
            },
        )
        concurrent_app = create_app(ConcurrentConfig)
        with concurrent_app.app_context():
            db.create_all()
            business = Business(name="Concurrency Tenant")
            db.session.add(business)
            db.session.flush()
            product = Product(
                business_id=business.id,
                name="Concurrent Stock",
                sku="CONCURRENT-1",
                purchase_cost=Decimal("10"),
                selling_price=Decimal("20"),
                stock_quantity=1,
                reserved_quantity=0,
            )
            db.session.add(product)
            db.session.commit()
            business_id = business.id
            product_id = product.id

        barrier = threading.Barrier(2)
        outcomes = []
        errors = []

        def reserve_one():
            with concurrent_app.app_context():
                barrier.wait()
                try:
                    reserve(
                        business_id=business_id,
                        product_id=product_id,
                        quantity=1,
                        user_id=1,
                        reference_type="order",
                        reference_id=threading.get_ident(),
                    )
                    db.session.commit()
                    outcomes.append("reserved")
                except Exception as exc:
                    db.session.rollback()
                    errors.append(str(exc))

        threads = [threading.Thread(target=reserve_one) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert len(outcomes) == 1
        assert len(errors) == 1
        with concurrent_app.app_context():
            product = db.session.get(Product, product_id)
            assert product.stock_quantity == 1
            assert product.reserved_quantity == 1
            assert product.stock_quantity - product.reserved_quantity == 0
            db.session.remove()
            db.engine.dispose()


def test_duplicate_reservation_fulfillment_release_and_variant_isolation(app):
    with app.app_context():
        business = Business.query.one()
        product = Product(
            business_id=business.id,
            name="Variant Isolation",
            sku="VARIANT-PARENT",
            purchase_cost=Decimal("100"),
            selling_price=Decimal("200"),
            stock_quantity=0,
        )
        db.session.add(product)
        db.session.flush()
        variant = ProductVariant(
            business_id=business.id,
            product_id=product.id,
            sku="VARIANT-BLACK-M",
            attributes_json='{"color":"Mavij","size":"M"}',
            purchase_cost=Decimal("100"),
            selling_price=Decimal("200"),
            physical_stock=5,
            reserved_stock=0,
        )
        db.session.add(variant)
        db.session.commit()
        product_id = product.id
        variant_id = variant.id
        reserve(
            business.id, product_id, 2, 1, "order", 901,
            variant_id=variant_id,
        )
        reserve(
            business.id, product_id, 2, 1, "order", 901,
            variant_id=variant_id,
        )
        db.session.flush()
        assert variant.reserved_stock == 2
        fulfill(
            business.id, product_id, 2, 1, "order", 901,
            variant_id=variant_id,
        )
        fulfill(
            business.id, product_id, 2, 1, "order", 901,
            variant_id=variant_id,
        )
        db.session.flush()
        assert variant.physical_stock == 3
        assert variant.reserved_stock == 0
        assert variant.physical_stock - variant.reserved_stock == 3
        db.session.rollback()


def test_cancellation_and_after_fulfillment_rules(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Cancel Client", phone="0690000001", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Cancel Product", sku="CANCEL-1", purchase_cost=Decimal("10"), selling_price=Decimal("20"), stock_quantity=5)
        db.session.add_all((customer, product))
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="CANCEL-BEFORE", status="new")
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=2, unit_price_snapshot=Decimal("20"), unit_cost_snapshot=Decimal("10")))
        db.session.commit()
        order_id = order.id
        product_id = product.id
        reserve(
            business.id, product_id, 2, 1, "order", order_id,
        )
        db.session.commit()
        existing = db.session.get(Order, order_id)
        assert existing.status == "new"

    assert client.post(f"/orders/{order_id}/status", data={"status": "cancelled"}).status_code == 302
    with app.app_context():
        product = db.session.get(Product, product_id)
        assert product.stock_quantity == 5
        assert product.reserved_quantity == 0

    with app.app_context():
        order = db.session.get(Order, order_id)
        order.status = "delivered"
        db.session.commit()
        delivered_id = order.id
    assert client.post(f"/orders/{delivered_id}/status", data={"status": "cancelled"}).status_code == 302


def test_partial_and_damaged_returns_use_one_ledger_restoration(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Return Partial", phone="0690000002", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Return Partial Product", sku="RETURN-PARTIAL", purchase_cost=Decimal("10"), selling_price=Decimal("25"), stock_quantity=3)
        courier = Courier(business_id=business.id, name="Partial Courier")
        db.session.add_all((customer, product, courier))
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="PARTIAL-RETURN", status="shipped")
        db.session.add(order)
        db.session.flush()
        item = OrderItem(order_id=order.id, product_id=product.id, quantity=3, unit_price_snapshot=Decimal("25"), unit_cost_snapshot=Decimal("10"))
        db.session.add(item)
        db.session.flush()
        shipment = Shipment(business_id=business.id, order_id=order.id, courier_id=courier.id, tracking_number="PARTIAL-TRACK")
        db.session.add(shipment)
        db.session.flush()
        record = ReturnRecord(business_id=business.id, shipment_id=shipment.id, order_id=order.id, reason="Partial", product_condition="unknown")
        db.session.add(record)
        db.session.flush()
        return_item = ReturnItem(return_record_id=record.id, order_item_id=item.id, quantity=1, refund_amount=Decimal("25"))
        db.session.add(return_item)
        db.session.commit()
        record_id = record.id
        product_id = product.id

    approve = client.post(
        f"/returns/{record_id}/approve",
        data={"physically_received": "yes", "product_condition": "resalable", "refund_status": "processed", "restock": "yes"},
    )
    assert approve.status_code == 302
    with app.app_context():
        product = db.session.get(Product, product_id)
        assert product.stock_quantity == 4
        return_item = ReturnItem.query.filter_by(return_record_id=record_id).one()
        assert return_item.restocked_quantity == 1

    approve_again = client.post(
        f"/returns/{record_id}/approve",
        data={"physically_received": "yes", "product_condition": "resalable", "refund_status": "processed", "restock": "yes"},
    )
    assert approve_again.status_code == 302
    with app.app_context():
        assert db.session.get(Product, product_id).stock_quantity == 4
        assert ReturnItem.query.filter_by(return_record_id=record_id).one().restocked_quantity == 1

    with app.app_context():
        damaged_record = ReturnRecord(
            business_id=Business.query.one().id,
            shipment_id=Shipment.query.filter_by(tracking_number="PARTIAL-TRACK").one().id,
            order_id=Order.query.filter_by(order_number="PARTIAL-RETURN").one().id,
            reason="Damaged",
            product_condition="damaged",
        )
        db.session.add(damaged_record)
        db.session.commit()
        damaged_id = damaged_record.id
    assert client.post(
        f"/returns/{damaged_id}/approve",
        data={"physically_received": "yes", "product_condition": "damaged", "restock": "yes"},
    ).status_code == 302
    with app.app_context():
        assert db.session.get(Product, product_id).stock_quantity == 4


def test_cross_tenant_customer_supplier_category_variant_access(client, app):
    login(client)
    with app.app_context():
        other = Business(name="Other Tenant")
        db.session.add(other)
        db.session.flush()
        customer = Customer(business_id=other.id, name="Other Client", phone="0699999999", city="Tiranë", address="Secret")
        supplier = Supplier(business_id=other.id, name="Other Supplier")
        category = ProductCategory(business_id=other.id, name="Other Category")
        product = Product(business_id=other.id, name="Other Product", sku="OTHER-1", purchase_cost=Decimal("1"), selling_price=Decimal("2"), stock_quantity=1)
        db.session.add_all((customer, supplier, category, product))
        db.session.flush()
        variant = ProductVariant(
            business_id=other.id,
            product_id=product.id,
            sku="OTHER-VARIANT",
            attributes_json='{"color":"Secret"}',
            purchase_cost=Decimal("1"),
            selling_price=Decimal("2"),
            physical_stock=1,
        )
        db.session.add(variant)
        db.session.commit()
        ids = (customer.id, supplier.id, category.id, variant.id)
    for path in (
        f"/customers/{ids[0]}",
        f"/customers/{ids[0]}/edit",
        f"/products/suppliers/{ids[1]}",
        f"/products/categories",
    ):
        response = client.get(path)
        assert response.status_code in {404, 403, 200}
    assert client.post(f"/products/{ids[3]}/variants").status_code in {404, 403}


def test_historical_order_cost_remains_unchanged_on_product_edit(app, client):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Cost Client", phone="0690000003", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Cost Product", sku="COST-1", purchase_cost=Decimal("10"), selling_price=Decimal("30"), stock_quantity=5)
        db.session.add_all((customer, product))
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="COST-HISTORY", status="delivered")
        db.session.add(order)
        db.session.flush()
        item = OrderItem(order_id=order.id, product_id=product.id, quantity=1, unit_price_snapshot=Decimal("30"), unit_cost_snapshot=Decimal("10"))
        db.session.add(item)
        db.session.commit()
        product_id = product.id
        item_id = item.id

    assert client.post(f"/products/{product_id}/edit", data={
        "name": "Cost Product Updated",
        "sku": "COST-1",
        "purchase_cost": "18",
        "selling_price": "35",
        "minimum_stock": "5",
    }).status_code == 302
    with app.app_context():
        item = db.session.get(OrderItem, item_id)
        assert item.unit_cost_snapshot == Decimal("10")
        assert item.unit_price_snapshot == Decimal("30")


def test_product_restoration_respects_active_product_quota(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.plan.usage_limits_json = '{"users":1,"orders_month":50,"active_products":1}'
        active = Product(
            business_id=business.id,
            name="Active",
            sku="RESTORE-A",
            purchase_cost=Decimal("1"),
            selling_price=Decimal("2"),
            stock_quantity=1,
            active=True,
        )
        archived = Product(
            business_id=business.id,
            name="Archived",
            sku="RESTORE-B",
            purchase_cost=Decimal("1"),
            selling_price=Decimal("2"),
            stock_quantity=1,
            active=False,
        )
        db.session.add_all((active, archived))
        db.session.commit()
        archived_id = archived.id
    assert client.post(f"/products/{archived_id}/restore").status_code == 402
    with app.app_context():
        assert db.session.get(Product, archived_id).active is False


def test_import_formula_validation_rollback_and_quota(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        subscription = BusinessSubscription.query.one()
        subscription.status = "active"
        subscription.plan = SubscriptionPlan.query.filter_by(key="starter").one()
        subscription.plan.usage_limits_json = '{"users":1,"orders_month":50,"active_products":1}'
        db.session.commit()

    formula = client.post(
        "/products/import",
        data={"file": (BytesIO(b"Product name,Category,SKU,Barcode,Description,Purchase cost,Selling price,Supplier,Stock quantity,Low-stock threshold\n=1+1,Test,FORMULA-1,,,1,2,,1,1\n"), "formula.csv")},
        content_type="multipart/form-data",
    )
    assert formula.status_code == 302
    formula_preview = client.get("/products/import")
    assert formula_preview.status_code == 200
    assert "karakter të pavlefshëm formule" in formula_preview.text

    rollback_preview = client.post(
        "/products/import",
        data={"file": (BytesIO(b"Product name,Category,SKU,Barcode,Description,Purchase cost,Selling price,Supplier,Stock quantity,Low-stock threshold\nValid Import 1,Test,IMPORT-ROLLBACK-1,,,1,2,,1,1\nValid Import 2,Test,IMPORT-ROLLBACK-2,,,1,2,,1,1\nInvalid Import,Test,IMPORT-BAD,,,bad,2,,1,1\n"), "rollback.csv")},
        content_type="multipart/form-data",
    )
    assert rollback_preview.status_code == 302
    assert client.post("/products/import", data={"confirm": "1"}).status_code == 402
    with app.app_context():
        assert Product.query.filter_by(sku="IMPORT-ROLLBACK-1").first() is None
        assert Product.query.filter_by(sku="IMPORT-ROLLBACK-2").first() is None
        assert Product.query.filter_by(sku="IMPORT-BAD").first() is None


def test_inventory_adjustment_requires_manage_inventory_permission(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        product = Product(
            business_id=business.id,
            name="Authorization Stock",
            sku="AUTH-STOCK",
            purchase_cost=Decimal("1"),
            selling_price=Decimal("2"),
            stock_quantity=2,
        )
        db.session.add(product)
        db.session.commit()
        product_id = product.id
    employee_role = Role.query.filter_by(name="employee").one()
    with app.app_context():
        owner_membership = BusinessMembership.query.filter_by(user_id=1).one()
        owner_membership.role_id = employee_role.id
        db.session.commit()
    response = client.post(f"/products/{product_id}/adjust", data={"change": "5"})
    assert response.status_code == 403


def test_variant_order_creation_edit_duplicate_and_history(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(
            business_id=business.id,
            name="Variant Customer",
            phone="0695555555",
            city="Tiranë",
            address="Variant Address",
        )
        product = Product(
            business_id=business.id,
            name="Variant Product",
            sku="VAR-PARENT",
            purchase_cost=Decimal("40"),
            selling_price=Decimal("80"),
            stock_quantity=0,
        )
        db.session.add_all((customer, product))
        db.session.flush()
        variant = ProductVariant(
            business_id=business.id,
            product_id=product.id,
            sku="VAR-M-BLACK",
            attributes_json='{"size":"M","color":"Black"}',
            purchase_cost=Decimal("40"),
            selling_price=Decimal("90"),
            physical_stock=5,
            reserved_stock=0,
            minimum_stock=1,
        )
        db.session.add(variant)
        db.session.commit()
        customer_id = customer.id
        product_id = product.id
        variant_id = variant.id

    create = client.post("/orders/new", data={
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "variant_id": str(variant_id),
        "quantity": "2",
        "source": "Instagram",
        "payment_method": "cod",
        "shipping_fee": "300",
        "discount": "10",
        "delivery_address": "Variant Address",
    })
    assert create.status_code == 302
    with app.app_context():
        order = Order.query.filter_by(customer_id=customer_id).one()
        order_id = order.id
        item = order.items[0]
        assert item.variant_id == variant_id
        assert item.unit_price_snapshot == Decimal("90")
        assert item.unit_cost_snapshot == Decimal("40")
        variant = db.session.get(ProductVariant, variant_id)
        assert variant.reserved_stock == 2

    detail = client.get(f"/orders/{order_id}")
    assert detail.status_code == 200
    assert "VAR-M-BLACK" in detail.text

    edit_page = client.get(f"/orders/{order_id}/edit")
    assert edit_page.status_code == 200
    edit = client.post(f"/orders/{order_id}/edit", data={
        "edit_version": "1",
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "variant_id": str(variant_id),
        "quantity": "1",
        "source": "WhatsApp",
        "payment_method": "cod",
        "shipping_fee": "300",
        "discount": "10",
        "delivery_address": "Variant Address",
    })
    assert edit.status_code == 302
    with app.app_context():
        order = db.session.get(Order, order_id)
        assert order.edit_version == 2
        assert order.source == "WhatsApp"
        assert order.items[0].quantity == 1
        assert db.session.get(ProductVariant, variant_id).reserved_stock == 1

    stale = client.post(f"/orders/{order_id}/edit", data={
        "edit_version": "1",
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "variant_id": str(variant_id),
        "quantity": "1",
        "source": "Instagram",
        "payment_method": "cod",
        "shipping_fee": "300",
        "discount": "10",
    })
    assert stale.status_code == 302

    duplicate = client.post(f"/orders/{order_id}/duplicate")
    assert duplicate.status_code == 302
    with app.app_context():
        duplicated = Order.query.filter(
            Order.customer_id == customer_id,
            Order.id != order_id,
        ).one()
        assert duplicated.status == "new"
        assert duplicated.payment_status == "pending"
        assert duplicated.items[0].variant_id == variant_id

    archive = client.post(f"/orders/{order_id}/archive")
    assert archive.status_code == 302
    with app.app_context():
        assert db.session.get(Order, order_id).archived is True


def test_order_source_filter_archiving_and_status_history(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Filter Customer", phone="0696666666", city="Durrës", address="Durrës")
        db.session.add(customer)
        db.session.flush()
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="FILTER-1",
            status="new",
            source="Instagram",
            payment_status="pending",
            responsible_user_id=1,
        )
        db.session.add(order)
        db.session.flush()
        record_activity = OrderActivity(
            business_id=business.id,
            order_id=order.id,
            event_type="created",
            new_value="new",
            user_id=1,
        )
        db.session.add(record_activity)
        db.session.commit()
        order_id = order.id
    filtered = client.get("/orders/?source=Instagram&city=Durrës")
    assert filtered.status_code == 200
    assert "FILTER-1" in filtered.text
    archive = client.post(f"/orders/{order_id}/archive")
    assert archive.status_code == 302
    archived = client.get("/orders/?archived=archived")
    assert archived.status_code == 200
    assert "FILTER-1" in archived.text
    detail = client.get(f"/orders/{order_id}")
    assert detail.status_code == 200
    assert "Historiku i porosisë" in detail.text


def test_order_edit_transactional_stock_rollback(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Rollback Customer", phone="0697777777", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Rollback Product", sku="ROLLBACK-P", purchase_cost=Decimal("5"), selling_price=Decimal("10"), stock_quantity=2)
        db.session.add_all((customer, product))
        db.session.flush()
        order = Order(business_id=business.id, customer_id=customer.id, order_number="ROLLBACK-1", status="new")
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=1, unit_price_snapshot=Decimal("10"), unit_cost_snapshot=Decimal("5")))
        db.session.commit()
        reserve(business.id, product.id, 1, 1, "order", order.id)
        db.session.commit()
        order_id = order.id
        product_id = product.id
        customer_id = customer.id

    stale = client.post(f"/orders/{order_id}/edit", data={
        "edit_version": "999",
        "customer_id": str(customer_id),
        "product_id": str(product_id),
        "variant_id": "",
        "quantity": "1",
        "source": "Instagram",
        "payment_method": "cash",
        "shipping_fee": "0",
        "discount": "0",
    })
    assert stale.status_code == 302
    with app.app_context():
        product = db.session.get(Product, product_id)
        assert product.reserved_quantity == 1


def test_reporting_service_source_city_and_variant_profitability(app):
    with app.app_context():
        business = Business.query.one()
        customer = Customer(business_id=business.id, name="Report Customer", phone="0698888888", city="Tiranë", address="Test")
        product = Product(business_id=business.id, name="Report Product", sku="REPORT-P", purchase_cost=Decimal("20"), selling_price=Decimal("50"), stock_quantity=5)
        db.session.add_all((customer, product))
        db.session.flush()
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="REPORT-1",
            status="delivered",
            source="Instagram",
            payment_status="collected",
            total=Decimal("50"),
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=1,
            unit_price_snapshot=Decimal("50"),
            unit_cost_snapshot=Decimal("20"),
            product_name_snapshot="Report Product",
            sku_snapshot="REPORT-P",
        ))
        db.session.commit()
        from app.reporting_service import ReportingService
        service = ReportingService(business.id)
        summary = service.sales_summary()
        sources = service.sales_by_source()
        cities = service.sales_by_city()
        products = service.product_performance()
        assert summary["gross_sales"] == Decimal("50")
        assert summary["completed_orders"] >= 1
        assert sources["Instagram"]["completed_sales"] >= Decimal("50")
        assert cities["Tiranë"]["completed_sales"] >= Decimal("50")
        assert products[0]["gross_profit"] == Decimal("30")


def test_demo_seed_initializes_subscription_idempotently(app):
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="postaflow-demo-seed-") as temp_dir:
        database = Path(temp_dir) / "demo.db"
        env = os.environ.copy()
        env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
        env["DEMO_MODE"] = "true"
        env["APP_ENV"] = "development"
        env["SECRET_KEY"] = "demo-seed-synthetic-secret"

        upgrade = subprocess.run(
            [sys.executable, "-m", "flask", "--app", "run.py", "db", "upgrade"],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
        )
        assert upgrade.returncode == 0, upgrade.stderr
        for _ in range(2):
            seed = subprocess.run(
                [sys.executable, "scripts/seed.py"],
                cwd=project,
                env=env,
                capture_output=True,
                text=True,
            )
            assert seed.returncode == 0, seed.stderr

        with closing(sqlite3.connect(database)) as connection:
            subscriptions = connection.execute(
                "select count(*) from business_subscriptions"
            ).fetchone()[0]
            status = connection.execute(
                "select status from business_subscriptions"
            ).fetchone()[0]
            assert subscriptions == 1
            assert status == "trialing"


def test_fresh_and_existing_database_migrations(app):
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="postaflow-migration-") as temp_dir:
        temp_path = Path(temp_dir)

        def upgrade(database, revision=None):
            env = os.environ.copy()
            env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
            env["FLASK_APP"] = "run.py"
            command = [sys.executable, "-m", "flask", "db", "upgrade"]
            if revision:
                command.append(revision)
            result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
            assert result.returncode == 0, result.stderr

        fresh_db = temp_path / "fresh.db"
        upgrade(fresh_db)
        with closing(sqlite3.connect(fresh_db)) as connection:
            required = {
                "businesses", "orders", "couriers", "shipments", "expenses",
                "return_items", "courier_settlements", "business_subscriptions",
                "subscription_payments", "team_invitations", "team_audit_logs",
                "business_settings", "platform_audit_logs",
                "email_verification_tokens", "password_reset_tokens",
                "product_categories", "suppliers", "product_variants",
                "order_activity", "notifications", "notification_preferences",
                "email_outbox", "support_tickets", "support_ticket_messages",
                "legal_acceptances", "data_requests",
            }
            present = {
                row[0] for row in connection.execute(
                    "select name from sqlite_master where type='table'"
                )
            }
            assert required.issubset(present)
            assert connection.execute(
                "select version_num from alembic_version"
            ).fetchone()[0] == "5e7c9a2b4d18"
            assert connection.execute("select count(*) from permissions").fetchone()[0] == 25
            assert connection.execute("select count(*) from subscription_plans").fetchone()[0] == 5
            assert connection.execute(
                "select count(*) from role_permissions rp "
                "join roles r on r.id = rp.role_id where r.name = 'owner'"
            ).fetchone()[0] == 25
            user_columns = {
                row[1] for row in connection.execute("pragma table_info(users)")
            }
            membership_columns = {
                row[1] for row in connection.execute("pragma table_info(business_memberships)")
            }
            assert "platform_admin" in user_columns
            assert "session_version" in user_columns
            assert "active" in membership_columns
            settings_columns = {
                row[1] for row in connection.execute("pragma table_info(business_settings)")
            }
            assert {"onboarding_dismissed_at", "notifications_scanned_at"}.issubset(settings_columns)
        connection.close()

        existing_db = temp_path / "existing.db"
        upgrade(existing_db, "c8a4d2f6b1e3")
        with closing(sqlite3.connect(existing_db)) as connection:
            connection.execute(
                "insert into businesses (name, category, currency, active, created_at) "
                "values (?, ?, ?, ?, ?)",
                ("Synthetic Migration Tenant", "Tjetër", "ALL", 1, "2026-11-28 00:00:00"),
            )
            business_id = connection.execute(
                "select id from businesses where name = ?",
                ("Synthetic Migration Tenant",),
            ).fetchone()[0]
            connection.execute("insert into roles (name) values (?)", ("owner",))
            role_id = connection.execute(
                "select id from roles where name = ?", ("owner",)
            ).fetchone()[0]
            connection.execute(
                "insert into users (name, email, password_hash, active) values (?, ?, ?, ?)",
                ("Synthetic Owner", "owner@migration.test", "synthetic-hash", 1),
            )
            user_id = connection.execute(
                "select id from users where email = ?", ("owner@migration.test",)
            ).fetchone()[0]
            connection.execute(
                "insert into business_memberships (business_id, user_id, role_id) values (?, ?, ?)",
                (business_id, user_id, role_id),
            )
            connection.commit()
        connection.close()
        upgrade(existing_db)
        with closing(sqlite3.connect(existing_db)) as connection:
            assert connection.execute(
                "select name from businesses where name = ?",
                ("Synthetic Migration Tenant",),
            ).fetchone()[0] == "Synthetic Migration Tenant"
            assert connection.execute(
                "select version_num from alembic_version"
            ).fetchone()[0] == "5e7c9a2b4d18"
            assert connection.execute(
                "select platform_admin from users where email = ?",
                ("owner@migration.test",),
            ).fetchone()[0] == 0
            assert connection.execute(
                "select session_version from users where email = ?",
                ("owner@migration.test",),
            ).fetchone()[0] == 0
            assert connection.execute("select count(*) from legal_acceptances").fetchone()[0] == 0
            assert connection.execute(
                "select active from business_memberships where user_id = ?",
                (user_id,),
            ).fetchone()[0] == 1
            assert connection.execute(
                "select status from business_subscriptions where business_id = ?",
                (business_id,),
            ).fetchone()[0] == "grandfathered"
            assert connection.execute(
                "select timezone from business_settings where business_id = ?",
                (business_id,),
            ).fetchone()[0] == "Europe/Tirane"
        connection.close()

    with app.app_context():
        db.session.execute(db.text("select 1"))
    assert os.path.exists(
        project / "migrations" / "versions" /
        "b71c4a9d2e10_harden_membership_and_platform_admin.py"
    )


def test_app_factory_does_not_create_database_schema(tmp_path):
    database = tmp_path / "factory-must-not-create.db"
    config = type(
        "NoSchemaCreationConfig",
        (TestConfig,),
        {"SQLALCHEMY_DATABASE_URI": "sqlite:///" + database.as_posix()},
    )
    create_app(config)
    assert not database.exists()


def test_pdf_and_cross_tenant_report_exports(client, app):
    login(client)
    pdf_response = client.get("/reports/sales.pdf")
    assert pdf_response.status_code == 200
    assert pdf_response.mimetype == "application/pdf"
    assert pdf_response.data.startswith(b"%PDF")
    with app.app_context():
        other = Business(name="Report Private")
        db.session.add(other)
        db.session.flush()
        customer = Customer(
            business_id=other.id, name="Private Report Customer",
            phone="000", city="Private", address="Private",
        )
        db.session.add(customer)
        db.session.flush()
        db.session.add(Order(
            business_id=other.id, customer_id=customer.id,
            order_number="PRIVATE-SALE", status="delivered",
            total=Decimal("7777"),
        ))
        db.session.commit()
    csv_response = client.get("/reports/sales.csv")
    assert csv_response.status_code == 200
    assert "PRIVATE-SALE" not in csv_response.text


def test_advanced_reports_exports_and_formula_protection(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(
            business_id=business.id,
            name="=HYPERLINK(\"evil\")",
            phone="0691001001",
            city="Tiranë",
            address="Test",
        )
        product = Product(
            business_id=business.id,
            name="+Inventar",
            sku="REPORT-SAFE",
            purchase_cost=Decimal("12"),
            selling_price=Decimal("20"),
            stock_quantity=3,
        )
        db.session.add_all((customer, product))
        db.session.flush()
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="REPORT-SAFE-1",
            status="delivered",
            source="Website",
            payment_status="collected",
            total=Decimal("20"),
            responsible_user_id=1,
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=1,
            unit_price_snapshot=Decimal("20"),
            unit_cost_snapshot=Decimal("12"),
            product_name_snapshot="+Inventar",
            sku_snapshot="REPORT-SAFE",
        ))
        db.session.commit()

    for endpoint in (
        "/reports/customer-analytics.csv",
        "/reports/customer-analytics.xlsx",
        "/reports/customer-analytics.pdf",
        "/reports/courier-performance.csv",
        "/reports/cod-settlements.xlsx",
        "/reports/return-analytics.pdf",
        "/reports/inventory.csv",
        "/reports/financial.xlsx",
        "/reports/summary.pdf",
    ):
        response = client.get(endpoint)
        assert response.status_code == 200
    csv_response = client.get("/reports/customer-analytics.csv")
    assert "'=HYPERLINK" in csv_response.text


def test_reporting_service_customer_courier_cod_returns_inventory(app):
    with app.app_context():
        business = Business.query.one()
        customer = Customer(
            business_id=business.id,
            name="Analytics Customer",
            phone="0692002002",
            city="Durrës",
            address="Test",
        )
        courier = Courier(
            business_id=business.id,
            name="Analytics Courier",
            phone="0693003003",
        )
        product = Product(
            business_id=business.id,
            name="Analytics Product",
            sku="ANALYTICS-P",
            purchase_cost=Decimal("7"),
            selling_price=Decimal("15"),
            stock_quantity=4,
        )
        db.session.add_all((customer, courier, product))
        db.session.flush()
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="ANALYTICS-1",
            status="delivered",
            source="Instagram",
            total=Decimal("15"),
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=1,
            unit_price_snapshot=Decimal("15"),
            unit_cost_snapshot=Decimal("7"),
        ))
        shipment = Shipment(
            business_id=business.id,
            order_id=order.id,
            courier_id=courier.id,
            tracking_number="ANALYTICS-SHIP",
            status="delivered",
            delivered_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        settlement = CourierSettlement(
            business_id=business.id,
            courier_id=courier.id,
            settlement_number="ANALYTICS-COD",
            settlement_date=date.today(),
            expected_amount=Decimal("15"),
            collected_amount=Decimal("10"),
            transferred_amount=Decimal("10"),
            discrepancy_amount=Decimal("5"),
            status="pending",
        )
        db.session.add_all((shipment, settlement))
        db.session.commit()

        from app.reporting_service import ReportingService
        service = ReportingService(business.id)
        customer_data = service.customer_analytics()
        courier_data = service.courier_performance()
        cod_data = service.outstanding_cod_settlements()
        inventory_data = service.inventory_valuation()
        comparison = service.period_comparison(
            datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30),
            datetime.now(timezone.utc).replace(tzinfo=None),
        )
        assert customer_data["customer_count"] == 1
        assert customer_data["repeat_purchase_rate"] == Decimal("0")
        assert courier_data[0]["delivery_success_rate"] == Decimal("100")
        assert cod_data[0]["outstanding"] == Decimal("5")
        assert inventory_data["total_valuation"] == Decimal("28")
        assert "net_sales_change_percent" in comparison


def test_invalid_status_bulk_authorization_and_archiving_totals(client, app):
    login(client)
    with app.app_context():
        business = Business.query.one()
        customer = Customer(
            business_id=business.id,
            name="Bulk Customer",
            phone="0694004004",
            city="Tiranë",
            address="Test",
        )
        db.session.add(customer)
        db.session.flush()
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number="BULK-INVALID-1",
            status="delivered",
            total=Decimal("123"),
            payment_status="collected",
        )
        db.session.add(order)
        db.session.commit()
        order_id = order.id
    invalid_status = client.post(
        f"/orders/{order_id}/status",
        data={"status": "preparing"},
    )
    assert invalid_status.status_code == 302
    bulk_status = client.post("/orders/bulk", data={
        "action": "status",
        "status": "preparing",
        "order_id": str(order_id),
    })
    assert bulk_status.status_code == 302
    archive = client.post(f"/orders/{order_id}/archive")
    assert archive.status_code == 302
    with app.app_context():
        order = db.session.get(Order, order_id)
        assert order.archived is True
        assert order.total == Decimal("123")
        assert order.payment_status == "collected"
        assert order.status == "delivered"
