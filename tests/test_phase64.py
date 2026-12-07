"""Phase 6.4: notifications, email outbox, help center, support, onboarding, legal pages."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import mock

import pytest

from app.extensions import db
from app.models import (
    Business, BusinessMembership, BusinessSettings, BusinessSubscription, Courier,
    CourierSettlement, Customer, EmailOutbox, MembershipPermission, Notification,
    NotificationPreference, Order, Permission, PlatformAuditLog, Product, ProductVariant, Role,
    Shipment, SubscriptionPlan, SupportTicket, SupportTicketMessage, User,
)
from app.notification_service import generate_all, scan_business, unread_count

from test_app import app, client, login, clear_cached_login_user  # noqa: F401  (fixtures)


def naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def owner_context():
    business = Business.query.filter_by(name="Test 1").one()
    owner = User.query.filter_by(email="owner@test.local").one()
    membership = BusinessMembership.query.filter_by(business_id=business.id, user_id=owner.id).one()
    return business, owner, membership


def add_member(business, email, role_name, password="password123"):
    user = User(name=email.split("@")[0], email=email, email_verified_at=naive_now())
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    role = Role.query.filter_by(name=role_name).one()
    membership = BusinessMembership(business_id=business.id, user_id=user.id, role_id=role.id)
    db.session.add(membership)
    db.session.flush()
    return user, membership


def add_business(name):
    business = Business(name=name)
    db.session.add(business)
    db.session.flush()
    db.session.add(BusinessSettings(business_id=business.id, timezone="Europe/Tirane"))
    legacy = SubscriptionPlan.query.filter_by(key="legacy").one()
    db.session.add(BusinessSubscription(business_id=business.id, plan_id=legacy.id, status="grandfathered"))
    db.session.flush()
    return business


def add_low_stock_product(business, sku="LOW-1", stock=2, minimum=5):
    product = Product(
        business_id=business.id, name=f"Produkt {sku}", sku=sku, selling_price=Decimal("100"),
        stock_quantity=stock, minimum_stock=minimum,
    )
    db.session.add(product)
    db.session.flush()
    return product


def login_as(client, email, password="password123"):
    return client.post("/auth/login", data={"email": email, "password": password})


def scan(app, business):
    with app.test_request_context("/"):
        created = scan_business(business)
        db.session.commit()
    return created


# --- notifications ----------------------------------------------------------

def test_low_stock_alert_is_created_once_per_episode(app):
    with app.app_context():
        business, owner, _ = owner_context()
        add_low_stock_product(business)
        db.session.commit()
        assert scan(app, business) == 1
        assert scan(app, business) == 0
        notification = Notification.query.one()
        assert notification.user_id == owner.id
        assert notification.category == "low_stock"
        assert notification.required_permission == "view_products"
        assert notification.link_path.startswith("/products/")


def test_variant_aware_low_stock_uses_available_stock(app):
    with app.app_context():
        business, _, _ = owner_context()
        product = add_low_stock_product(business, sku="VAR", stock=100, minimum=0)
        db.session.add(ProductVariant(
            business_id=business.id, product_id=product.id, sku="VAR-S", attributes_json='{"size":"S"}',
            selling_price=Decimal("100"), physical_stock=10, reserved_stock=8, minimum_stock=3,
        ))
        db.session.add(ProductVariant(
            business_id=business.id, product_id=product.id, sku="VAR-M", attributes_json='{"size":"M"}',
            selling_price=Decimal("100"), physical_stock=10, reserved_stock=0, minimum_stock=3,
        ))
        db.session.commit()
        assert scan(app, business) == 1
        assert "VAR-S" in Notification.query.one().title


def test_notifications_respect_permissions_and_tenant_isolation(app):
    with app.app_context():
        business, owner, _ = owner_context()
        employee, _ = add_member(business, "employee@test.local", "employee")
        other = add_business("Tjetër")
        other_owner, _ = add_member(other, "other@test.local", "owner")
        add_low_stock_product(business)
        db.session.commit()
        scan(app, business)
        recipients = {n.user_id for n in Notification.query.all()}
        assert recipients == {owner.id}  # employee lacks view_products; other tenant untouched
        assert employee.id not in recipients and other_owner.id not in recipients


def test_disabled_in_app_preference_suppresses_creation(app):
    with app.app_context():
        business, owner, _ = owner_context()
        db.session.add(NotificationPreference(
            business_id=business.id, user_id=owner.id, category="low_stock",
            in_app_enabled=False, email_enabled=False,
        ))
        add_low_stock_product(business)
        db.session.commit()
        assert scan(app, business) == 0


def test_revoked_permission_hides_existing_notifications(app):
    with app.app_context():
        business, owner, membership = owner_context()
        add_low_stock_product(business)
        db.session.commit()
        scan(app, business)
        assert unread_count(membership) == 1
        permission = Permission.query.filter_by(key="view_products").one()
        db.session.add(MembershipPermission(membership_id=membership.id, permission_id=permission.id, granted=False))
        db.session.commit()
        assert unread_count(membership) == 0


def test_order_shipment_cod_and_trial_alerts(app):
    with app.app_context():
        business, _, _ = owner_context()
        old = naive_now() - timedelta(days=10)
        customer = Customer(business_id=business.id, name="Klient", phone="0690000000", city="Tiranë", address="Rr. 1")
        db.session.add(customer)
        db.session.flush()
        stale = Order(business_id=business.id, customer_id=customer.id, order_number="PF-OLD", status="confirmed", created_at=old)
        fresh = Order(business_id=business.id, customer_id=customer.id, order_number="PF-NEW", status="new")
        shipped = Order(business_id=business.id, customer_id=customer.id, order_number="PF-SHIP", status="shipped", created_at=old)
        db.session.add_all([stale, fresh, shipped])
        courier = Courier(business_id=business.id, name="Korrier")
        db.session.add(courier)
        db.session.flush()
        db.session.add(Shipment(
            business_id=business.id, order_id=shipped.id, courier_id=courier.id,
            tracking_number="TRK-1", status="in_transit", shipped_at=old,
        ))
        db.session.add(CourierSettlement(
            business_id=business.id, courier_id=courier.id, settlement_number="S-1",
            settlement_date=old.date(), discrepancy_amount=Decimal("250.00"),
        ))
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).one()
        subscription.status = "trialing"
        subscription.plan_id = SubscriptionPlan.query.filter_by(key="trial").one().id
        subscription.trial_started_at = naive_now() - timedelta(days=12)
        subscription.trial_ends_at = naive_now() + timedelta(days=2, hours=1)
        db.session.commit()
        scan(app, business)
        keys = {n.dedupe_key for n in Notification.query.all()}
        assert f"order_delay:{stale.id}:confirmed" in keys
        assert not any(key.startswith(f"order_delay:{fresh.id}:") for key in keys)
        assert any(key.startswith("shipment_delay:") for key in keys)
        assert any(key.startswith("cod:") and key.endswith(":250.00") for key in keys)
        assert any(key.startswith("subscription:") and key.endswith(":3") for key in keys)
        before = Notification.query.count()
        scan(app, business)
        assert Notification.query.count() == before


def test_cli_generate_notifications(app):
    with app.app_context():
        business, _, _ = owner_context()
        add_low_stock_product(business)
        db.session.commit()
    runner = app.test_cli_runner()
    result = runner.invoke(args=["generate-notifications"])
    assert result.exit_code == 0, result.output
    assert "Notifications created: 1" in result.output
    result = runner.invoke(args=["generate-notifications"])
    assert "Notifications created: 0" in result.output


def test_notification_center_badge_mark_read_and_scoping(client, app):
    with app.app_context():
        business, owner, _ = owner_context()
        add_low_stock_product(business, sku="A")
        add_low_stock_product(business, sku="B")
        other = add_business("Tjetër")
        other_owner, _ = add_member(other, "other@test.local", "owner")
        foreign = Notification(
            business_id=other.id, user_id=other_owner.id, category="support",
            title="Huaj", dedupe_key="foreign", body="",
        )
        db.session.add(foreign)
        db.session.commit()
        foreign_id, owner_id = foreign.id, owner.id
    login(client)
    page = client.get("/notifications/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Stok i ulët: Produkt A" in html
    assert 'class="notification-badge">2<' in html
    assert "Huaj" not in html
    assert client.post(f"/notifications/{foreign_id}/read").status_code == 404
    with app.app_context():
        first = Notification.query.filter(Notification.title.like("%Produkt A%")).one()
        first_id, link = first.id, first.link_path
    opened = client.post(f"/notifications/{first_id}/read", data={"open": "1"})
    assert opened.status_code == 302 and opened.headers["Location"].endswith(link)
    assert 'class="notification-badge">1<' in client.get("/notifications/").get_data(as_text=True)
    client.post("/notifications/read-all")
    with app.app_context():
        assert Notification.query.filter_by(user_id=owner_id, read_at=None).count() == 0
        assert db.session.get(Notification, foreign_id).read_at is None
    assert client.get("/notifications/read-all").status_code == 405


def test_notification_preferences_only_show_permitted_categories(client, app):
    with app.app_context():
        business, _, _ = owner_context()
        add_member(business, "employee@test.local", "employee")
        db.session.commit()
    login_as(client, "employee@test.local")
    html = client.get("/notifications/preferences").get_data(as_text=True)
    assert "Porosi të vonuara" in html
    assert "Stok i ulët" not in html
    client.post("/notifications/preferences", data={"order_delay_in_app": "on", "order_delay_email": "on", "low_stock_email": "on"})
    with app.app_context():
        prefs = {p.category: p for p in NotificationPreference.query.all()}
        assert prefs["order_delay"].email_enabled is True
        assert "low_stock" not in prefs


def test_safe_link_rejects_external_targets():
    from app.notification_service import safe_link
    assert safe_link("/orders/1") == "/orders/1"
    for bad in ("//evil.example", "https://evil.example", "/\\evil", "", None, "javascript:alert(1)"):
        assert safe_link(bad) is None


# --- email outbox -------------------------------------------------------------

def test_email_outbox_never_sends_when_flag_disabled(app):
    app.config.update(SMTP_HOST="smtp.invalid", SMTP_FROM="noreply@invalid", NOTIFICATION_EMAILS_ENABLED=False)
    with app.app_context():
        business, owner, _ = owner_context()
        owner.name = "<script>alert(1)</script>"
        db.session.add(NotificationPreference(
            business_id=business.id, user_id=owner.id, category="low_stock",
            in_app_enabled=True, email_enabled=True,
        ))
        add_low_stock_product(business)
        db.session.commit()
        with mock.patch("smtplib.SMTP") as smtp:
            scan(app, business)
            smtp.assert_not_called()
        entry = EmailOutbox.query.one()
        assert entry.status == "suppressed"
        assert "<script>" not in entry.html_body
        assert "&lt;script&gt;" in entry.html_body


def test_email_outbox_preview_in_development_and_dev_view_guard(client, app):
    with app.app_context():
        business, owner, _ = owner_context()
        db.session.add(NotificationPreference(
            business_id=business.id, user_id=owner.id, category="low_stock",
            in_app_enabled=True, email_enabled=True,
        ))
        add_low_stock_product(business)
        db.session.commit()
    login(client)
    assert client.get("/notifications/dev-email-outbox").status_code == 404
    app.config["APP_ENV"] = "development"
    with app.app_context():
        business, _, _ = owner_context()
        scan(app, business)
        assert EmailOutbox.query.one().status == "preview"
    page = client.get("/notifications/dev-email-outbox")
    assert page.status_code == 200
    assert "PostaFlow: Stok i ulët" in page.get_data(as_text=True)


def test_purge_email_outbox_cli(app):
    with app.app_context():
        db.session.add(EmailOutbox(to_email="a@test.local", subject="s", text_body="t", status="preview",
                                   created_at=naive_now() - timedelta(days=40)))
        db.session.add(EmailOutbox(to_email="b@test.local", subject="s", text_body="t", status="preview"))
        db.session.commit()
    result = app.test_cli_runner().invoke(args=["purge-email-outbox", "--days", "30"])
    assert "removed: 1" in result.output
    with app.app_context():
        assert EmailOutbox.query.count() == 1


# --- help center -----------------------------------------------------------------

def test_help_center_public_pages_and_unknown_article(client):
    index = client.get("/ndihme/")
    assert index.status_code == 200
    assert "Pyetje të shpeshta" in index.text
    assert client.get("/ndihme/porosite").status_code == 200
    assert client.get("/ndihme/nuk-ekziston").status_code == 404


def test_help_search_ignores_diacritics(client):
    plain = client.get("/ndihme/kerko?q=stok+i+ulet").text
    accented = client.get("/ndihme/kerko?q=stok+i+ul%C3%ABt").text
    assert "Produktet, variantet dhe stoku" in plain
    assert "Produktet, variantet dhe stoku" in accented
    assert "Kthimet dhe rikthimi në stok" in client.get("/ndihme/kerko?q=kthim").text
    assert "Nuk u gjet asnjë rezultat" in client.get("/ndihme/kerko?q=zzzqqq").text
    escaped = client.get("/ndihme/kerko?q=%3Cscript%3E").text
    assert "<script>" not in escaped.split("</nav>", 1)[-1].split("<script src")[0]


def article_links(client, slug):
    text = client.get(f"/ndihme/{slug}").text
    if 'class="help-links"' not in text:
        return ""
    return text.split('class="help-links"', 1)[1].split("</div>", 1)[0]


def test_help_article_links_respect_permissions(client, app):
    assert 'href="/products/inventory"' not in article_links(client, "produktet-dhe-stoku")
    with app.app_context():
        business, _, _ = owner_context()
        add_member(business, "employee@test.local", "employee")
        db.session.commit()
    login_as(client, "employee@test.local")
    assert 'href="/products/inventory"' not in article_links(client, "produktet-dhe-stoku")
    assert 'href="/orders/"' in article_links(client, "porosite")
    client.post("/auth/logout")
    login(client)
    assert 'href="/products/inventory"' in article_links(client, "produktet-dhe-stoku")


def test_contextual_help_link_matches_module(client):
    login(client)
    assert 'href="/ndihme/fillimi-me-postaflow"' in client.get("/dashboard/").text
    assert 'href="/ndihme/porosite"' in client.get("/orders/").text
    assert 'href="/ndihme/rakordimi-cod"' in client.get("/reconciliation/").text


def test_help_articles_link_only_to_existing_endpoints(app):
    from app.help.content import ARTICLES, CONTEXT_MAP, get_article
    for article in ARTICLES:
        for _, endpoint, _ in article["links"]:
            assert endpoint in app.view_functions, endpoint
    for slug in CONTEXT_MAP.values():
        assert get_article(slug) is not None


# --- support tickets ---------------------------------------------------------------

def create_ticket(client, subject="Problem me stokun", body="Stoku nuk përditësohet pas porosisë."):
    return client.post("/support/new", data={
        "subject": subject, "category": "inventory", "priority": "normal", "body": body,
    })


def test_support_ticket_creation_validation_and_escaping(client, app):
    login(client)
    assert create_ticket(client, subject="x").status_code == 400
    response = create_ticket(client, body="<script>alert(1)</script> detaje")
    assert response.status_code == 302
    detail = client.get(response.headers["Location"])
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in detail.text
    with app.app_context():
        ticket = SupportTicket.query.one()
        assert ticket.status == "open" and len(ticket.messages) == 1


def test_support_ticket_visibility_and_tenant_isolation(client, app):
    with app.app_context():
        business, _, _ = owner_context()
        add_member(business, "employee@test.local", "employee")
        other = add_business("Tjetër")
        add_member(other, "other@test.local", "owner")
        db.session.commit()
    login(client)
    owner_ticket = create_ticket(client, subject="Kërkesa e pronarit").headers["Location"]
    client.post("/auth/logout")
    login_as(client, "employee@test.local")
    employee_ticket = create_ticket(client, subject="Kërkesa e punonjësit").headers["Location"]
    listing = client.get("/support/").text
    assert "Kërkesa e punonjësit" in listing and "Kërkesa e pronarit" not in listing
    assert client.get(owner_ticket).status_code == 404
    client.post("/auth/logout")
    login(client)
    listing = client.get("/support/").text
    assert "Kërkesa e punonjësit" in listing and "Kërkesa e pronarit" in listing
    client.post("/auth/logout")
    login_as(client, "other@test.local")
    assert client.get(owner_ticket).status_code == 404
    assert client.get(employee_ticket).status_code == 404
    assert client.post(owner_ticket + "/reply", data={"body": "Mesazh nga jashtë biznesit"}).status_code == 404
    assert client.post(owner_ticket + "/close").status_code == 404
    assert "Kërkesa e pronarit" not in client.get("/support/").text


def test_support_ticket_rate_limit(client, app):
    login(client)
    for index in range(10):
        assert create_ticket(client, subject=f"Kërkesa {index}").status_code == 302
    limited = create_ticket(client, subject="Kërkesa e tepërt")
    assert limited.status_code == 400
    with app.app_context():
        assert SupportTicket.query.count() == 10


def test_expired_subscription_can_still_open_support_ticket(client, app):
    with app.app_context():
        business, _, _ = owner_context()
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).one()
        subscription.status = "expired"
        db.session.commit()
    login(client)
    assert create_ticket(client).status_code == 302


def test_closed_ticket_refuses_replies(client, app):
    login(client)
    location = create_ticket(client).headers["Location"]
    client.post(location + "/close")
    client.post(location + "/reply", data={"body": "Mesazh pas mbylljes së kërkesës"})
    with app.app_context():
        ticket = SupportTicket.query.one()
        assert ticket.status == "closed" and len(ticket.messages) == 1


def make_platform_admin(email="admin@platform.local"):
    admin = User(name="Admin", email=email, platform_admin=True, email_verified_at=naive_now())
    admin.set_password("password123")
    db.session.add(admin)
    db.session.flush()
    return admin


def test_platform_admin_support_reply_internal_note_audit_and_notification(client, app):
    login(client)
    location = create_ticket(client).headers["Location"]
    ticket_id = int(location.rstrip("/").rsplit("/", 1)[-1])
    assert client.get("/platform-admin/support").status_code == 403
    assert client.post(f"/platform-admin/support/{ticket_id}/reply", data={"body": "Përgjigje e paautorizuar"}).status_code == 403
    client.post("/auth/logout")
    with app.app_context():
        make_platform_admin()
        db.session.commit()
    login_as(client, "admin@platform.local")
    assert client.get("/platform-admin/support").status_code == 200
    client.post(f"/platform-admin/support/{ticket_id}/reply", data={"body": "Shënim i brendshëm sekret", "internal": "on"})
    client.post(f"/platform-admin/support/{ticket_id}/reply", data={"body": "Ju lutem provoni përsëri tani."})
    client.post(f"/platform-admin/support/{ticket_id}/update", data={"status": "resolved", "priority": "high", "assign": "me"})
    with app.app_context():
        ticket = db.session.get(SupportTicket, ticket_id)
        assert ticket.status == "resolved" and ticket.priority == "high" and ticket.assigned_admin_id is not None
        actions = [log.action for log in PlatformAuditLog.query.all()]
        assert {"support_internal_note", "support_reply", "support_ticket_updated"}.issubset(actions)
        _, owner, _ = owner_context()
        notes = Notification.query.filter_by(user_id=owner.id, category="support").all()
        assert len(notes) == 1  # internal notes do not notify
    client.post("/auth/logout")
    login(client)
    detail = client.get(location).text
    assert "Ju lutem provoni përsëri tani." in detail
    assert "Shënim i brendshëm sekret" not in detail
    assert "Përgjigje e re për kërkesën" in client.get("/notifications/").text


# --- onboarding --------------------------------------------------------------------

def test_onboarding_checklist_reflects_records_and_is_dismissible(client, app):
    login(client)
    dashboard = client.get("/dashboard/").text
    assert "Përgatitni biznesin në PostaFlow" in dashboard
    # The fixture business is grandfathered, so "subscription reviewed" is already complete.
    assert "1 nga 8 hapa" in dashboard
    with app.app_context():
        business, _, _ = owner_context()
        add_low_stock_product(business)
        db.session.commit()
    assert "2 nga 8 hapa" in client.get("/onboarding/").text
    assert client.get("/onboarding/dismiss").status_code == 405
    client.post("/onboarding/dismiss")
    assert "Përgatitni biznesin në PostaFlow" not in client.get("/dashboard/").text
    client.post("/onboarding/restore")
    assert "Përgatitni biznesin në PostaFlow" in client.get("/dashboard/").text


def test_onboarding_dismiss_requires_manage_settings(client, app):
    with app.app_context():
        business, _, _ = owner_context()
        add_member(business, "employee@test.local", "employee")
        db.session.commit()
    login_as(client, "employee@test.local")
    page = client.get("/onboarding/").text
    assert "Kërkon leje nga pronari" in page  # e.g. products step without manage_products
    assert 'action="/onboarding/dismiss"' not in page
    assert client.post("/onboarding/dismiss").status_code == 403
    with app.app_context():
        business, _, _ = owner_context()
        assert business.settings.onboarding_dismissed_at is None


# --- legal pages ---------------------------------------------------------------------

LEGAL_PATHS = ("/privatesia", "/kushtet", "/politika-e-abonimit", "/anulimi", "/cookies")


def test_legal_pages_are_public_drafts_with_placeholders(client):
    for path in LEGAL_PATHS:
        response = client.get(path)
        assert response.status_code == 200, path
        assert "DRAFT — kërkon rishikim ligjor profesional" in response.text, path
        assert "[Për t'u plotësuar]" in response.text, path


def test_legal_pages_use_configured_entity_details(client, app):
    app.config.update(LEGAL_ENTITY_NAME="Shembull SHPK", PRIVACY_CONTACT_EMAIL="privacy@example.test")
    text = client.get("/privatesia").text
    assert "Shembull SHPK" in text and "privacy@example.test" in text


def test_legal_links_on_landing_and_auth_pages(client):
    landing = client.get("/").text
    for path in LEGAL_PATHS:
        assert f'href="{path}"' in landing, path
    register = client.get("/auth/register").text
    assert "Duke u regjistruar, pranoni" in register and 'href="/kushtet"' in register
    assert 'href="/privatesia"' in client.get("/auth/login").text


def test_scan_and_onboarding_work_without_settings_row(client, app):
    """Seed-created businesses may lack a business_settings row (found in browser verification)."""
    with app.app_context():
        business, _, _ = owner_context()
        db.session.delete(db.session.get(BusinessSettings, business.id))
        add_low_stock_product(business)
        db.session.commit()
    login(client)
    assert client.get("/dashboard/").status_code == 200
    with app.app_context():
        business, _, _ = owner_context()
        assert Notification.query.filter_by(category="low_stock").count() == 1
        assert db.session.get(BusinessSettings, business.id).notifications_scanned_at is not None
    assert client.post("/onboarding/dismiss").status_code == 302
