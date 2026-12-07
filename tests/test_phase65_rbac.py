"""Phase 6.5: role-based access matrix and tenant isolation.

Role grants are taken verbatim from the production RBAC migration
(d4e6f82a9c31), so these tests check the permissions real tenants get.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import (
    Business, BusinessMembership, BusinessSubscription, Courier, CourierSettlement, Customer,
    Expense, Notification, Order, OrderItem, Product, ReturnRecord, Role, Shipment,
    SubscriptionPlan, Supplier, SupportTicket, User,
)

from test_app import app, client, login  # noqa: F401  (fixtures)
from test_phase65 import add_role_user, login_as, role_defaults, seed_production_roles

ROLES = ("owner", "manager", "employee", "sales", "warehouse", "finance")

# (method, path, required permission keys). Paths need no object ids.
ENDPOINTS = (
    ("GET", "/dashboard/", {"view_dashboard"}),
    ("GET", "/orders/", {"view_orders"}),
    ("GET", "/orders/new", {"create_orders"}),
    ("GET", "/orders/bulk/export.csv", {"view_orders", "export_business_data"}),
    ("GET", "/customers/", {"view_customers"}),
    ("GET", "/customers/new", {"manage_customers"}),
    ("GET", "/customers/export.csv", {"view_customers", "export_business_data"}),
    ("GET", "/customers/export.xlsx", {"view_customers", "export_business_data"}),
    ("GET", "/products/", {"view_products"}),
    ("GET", "/products/new", {"manage_products"}),
    ("GET", "/products/inventory", {"view_products"}),
    ("GET", "/products/categories", {"manage_products"}),
    ("GET", "/products/import", {"manage_products"}),
    ("GET", "/products/export.csv", {"view_products", "export_business_data"}),
    ("GET", "/products/export.xlsx", {"view_products", "export_business_data"}),
    ("GET", "/shipments/", {"view_shipments"}),
    ("GET", "/shipments/new", {"manage_shipments"}),
    ("GET", "/shipments/manifest", {"view_shipments"}),
    ("GET", "/shipments/export/csv", {"view_shipments", "export_business_data"}),
    ("GET", "/couriers/", {"view_couriers"}),
    ("GET", "/couriers/new", {"manage_couriers"}),
    ("GET", "/reconciliation/", {"view_settlements"}),
    ("GET", "/reconciliation/new", {"manage_settlements"}),
    ("GET", "/returns/", {"view_returns"}),
    ("GET", "/returns/new", {"manage_returns"}),
    ("GET", "/expenses/", {"view_expenses"}),
    ("GET", "/expenses/new", {"manage_expenses"}),
    ("GET", "/expenses/export/csv", {"view_expenses", "export_business_data"}),
    ("GET", "/financial/", {"view_financial_reports"}),
    ("GET", "/financial/profitability", {"view_financial_reports"}),
    ("GET", "/reports/", {"view_sales_reports"}),
    ("GET", "/reports/sales.csv", {"view_sales_reports", "export_business_data"}),
    ("GET", "/reports/summary.xlsx", {"view_sales_reports", "export_business_data"}),
    ("GET", "/reports/sales.pdf", {"view_financial_reports", "export_business_data"}),
    ("GET", "/reports/inventory.csv", {"view_products", "export_business_data"}),
    ("GET", "/reports/financial.csv", {"view_financial_reports", "export_business_data"}),
    ("GET", "/team/", {"manage_team"}),
    ("GET", "/settings/", {"manage_settings"}),
    ("GET", "/subscription/", {"view_dashboard"}),
    # Available to every member of the business.
    ("GET", "/notifications/", set()),
    ("GET", "/support/", set()),
    ("GET", "/onboarding/", set()),
    ("GET", "/settings/password", set()),
    # Mutations (empty/invalid bodies are fine: only the permission gate is checked).
    ("POST", "/orders/new", {"create_orders"}),
    ("POST", "/orders/bulk", {"edit_orders"}),
    ("POST", "/customers/new", {"manage_customers"}),
    ("POST", "/products/new", {"manage_products"}),
    ("POST", "/couriers/new", {"manage_couriers"}),
    ("POST", "/expenses/new", {"manage_expenses"}),
    ("POST", "/reconciliation/new", {"manage_settlements"}),
    ("POST", "/reconciliation/import", {"manage_settlements"}),
    ("POST", "/onboarding/dismiss", {"manage_settings"}),
    ("POST", "/team/", {"manage_team"}),
    ("POST", "/subscription/", {"view_dashboard", "manage_subscription"}),
)

POST_BODIES = {
    "/orders/bulk": {"action": "archive", "order_id": "999999"},
    "/team/": {"email": "invitee@example.com", "role": "employee"},
}


@pytest.mark.parametrize("role_name", ROLES)
def test_role_permission_matrix(client, app, role_name):
    seed_production_roles(app)
    grants = role_defaults()[role_name]
    if role_name == "owner":
        login(client)
    else:
        login_as(client, add_role_user(app, role_name))
    failures = []
    for method, path, required in ENDPOINTS:
        if method == "GET":
            response = client.get(path)
        else:
            response = client.post(path, data=POST_BODIES.get(path, {}))
        allowed = required <= grants
        if allowed and response.status_code == 403:
            failures.append(f"{method} {path}: allowed for {role_name} but got 403")
        if not allowed and response.status_code != 403:
            failures.append(f"{method} {path}: expected 403 for {role_name}, got {response.status_code}")
        if allowed and response.status_code >= 500:
            failures.append(f"{method} {path}: server error {response.status_code}")
    assert not failures, failures


PLATFORM_ADMIN_PATHS = (
    ("GET", "/platform-admin/"),
    ("GET", "/platform-admin/businesses"),
    ("GET", "/platform-admin/plans"),
    ("GET", "/platform-admin/audit"),
    ("GET", "/platform-admin/support"),
    ("GET", "/platform-admin/support/1"),
    ("POST", "/platform-admin/businesses/1/status"),
    ("POST", "/platform-admin/businesses/1/extend-trial"),
    ("POST", "/platform-admin/plans"),
    ("POST", "/platform-admin/subscriptions/payments/1/confirm"),
    ("POST", "/platform-admin/subscriptions/payments/1/reject"),
    ("POST", "/platform-admin/support/1/reply"),
    ("POST", "/platform-admin/support/1/update"),
    ("GET", "/platform-admin/data-requests"),
    ("POST", "/platform-admin/data-requests/1/update"),
)


def test_tenant_owner_cannot_reach_any_platform_admin_route(client, app):
    login(client)
    for method, path in PLATFORM_ADMIN_PATHS:
        response = client.get(path) if method == "GET" else client.post(path)
        assert response.status_code == 403, (method, path, response.status_code)


def naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def foreign_business_objects(app):
    """A second tenant with one object of every type; returns their ids."""
    with app.app_context():
        other = Business(name="Biznes i huaj")
        db.session.add(other)
        db.session.flush()
        owner_role = Role.query.filter_by(name="owner").one()
        stranger = User(name="Huaj", email="stranger@test.local", email_verified_at=naive_now())
        stranger.set_password("password123")
        db.session.add(stranger)
        db.session.flush()
        membership = BusinessMembership(business_id=other.id, user_id=stranger.id, role_id=owner_role.id)
        customer = Customer(business_id=other.id, name="Klient i huaj", phone="+355690009999",
                            city="Durrës", address="Rruga e huaj")
        product = Product(business_id=other.id, name="Produkt i huaj", sku="FOREIGN-1",
                          selling_price=Decimal("10"), stock_quantity=5)
        supplier = Supplier(business_id=other.id, name="Furnitor i huaj")
        courier = Courier(business_id=other.id, name="Korrier i huaj")
        db.session.add_all([membership, customer, product, supplier, courier])
        db.session.flush()
        order = Order(business_id=other.id, customer_id=customer.id, order_number="FOREIGN-ORD",
                      status="delivered", total=Decimal("10"))
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=1,
                                 unit_price_snapshot=Decimal("10"), unit_cost_snapshot=Decimal("5")))
        shipment = Shipment(business_id=other.id, order_id=order.id, courier_id=courier.id,
                            tracking_number="FOREIGN-TRK", status="delivered")
        db.session.add(shipment)
        db.session.flush()
        record = ReturnRecord(business_id=other.id, shipment_id=shipment.id, order_id=order.id,
                              reason="x", shipping_expense=Decimal("0"))
        expense = Expense(business_id=other.id, description="Huaj", category="Tjetër",
                          amount=Decimal("1"), currency="ALL", expense_date=naive_now().date(),
                          payment_method="Kartë", document_path="uploads/0/none.pdf",
                          original_name="none.pdf")
        settlement = CourierSettlement(business_id=other.id, courier_id=courier.id,
                                       settlement_number="FOREIGN-S", settlement_date=naive_now().date(),
                                       status="draft")
        ticket = SupportTicket(business_id=other.id, created_by_id=stranger.id, subject="Huaj")
        notification = Notification(business_id=other.id, user_id=stranger.id, category="system",
                                    title="Huaj", dedupe_key="foreign")
        db.session.add_all([record, expense, settlement, ticket, notification])
        db.session.commit()
        return {
            "order": order.id, "customer": customer.id, "product": product.id,
            "supplier": supplier.id, "courier": courier.id, "shipment": shipment.id,
            "return": record.id, "expense": expense.id, "settlement": settlement.id,
            "ticket": ticket.id, "notification": notification.id, "membership": membership.id,
        }


def test_foreign_tenant_objects_are_never_reachable(client, app):
    ids = foreign_business_objects(app)
    login(client)
    gets = (
        f"/orders/{ids['order']}", f"/orders/{ids['order']}/edit", f"/orders/{ids['order']}/print",
        f"/orders/{ids['order']}/packing", f"/orders/{ids['order']}/print.pdf",
        f"/customers/{ids['customer']}", f"/customers/{ids['customer']}/edit",
        f"/products/{ids['product']}", f"/products/{ids['product']}/edit",
        f"/products/suppliers/{ids['supplier']}", f"/couriers/{ids['courier']}/edit",
        f"/expenses/{ids['expense']}/edit", f"/expenses/document/{ids['expense']}",
        f"/reconciliation/{ids['settlement']}", f"/support/{ids['ticket']}",
    )
    for path in gets:
        response = client.get(path)
        assert response.status_code in (403, 404), (path, response.status_code)
    posts = (
        (f"/orders/{ids['order']}/status", {"status": "returned"}),
        (f"/shipments/{ids['shipment']}/status", {"status": "returned"}),
        (f"/returns/{ids['return']}/approve", {"physically_received": "yes",
                                               "product_condition": "resalable", "restock": "yes"}),
        (f"/notifications/{ids['notification']}/read", {}),
        (f"/support/{ids['ticket']}/reply", {"body": "Mesazh i huaj"}),
        (f"/support/{ids['ticket']}/close", {}),
        (f"/team/memberships/{ids['membership']}/role", {"role": "employee"}),
        (f"/team/memberships/{ids['membership']}/deactivate", {}),
        ("/shipments/new", {"order_id": str(ids["order"]), "courier_id": str(ids["courier"]),
                            "tracking_number": "X"}),
    )
    for path, data in posts:
        response = client.post(path, data=data)
        assert response.status_code in (403, 404), (path, response.status_code)

    # Bulk/list endpoints silently ignore foreign ids instead of exposing them.
    export = client.get(f"/orders/bulk/export.csv?order_id={ids['order']}").get_data(as_text=True)
    assert "FOREIGN-ORD" not in export
    assert client.get(f"/orders/packing-list?order_id={ids['order']}").status_code == 302
    assert client.get(f"/shipments/bulk?order_id={ids['order']}").status_code == 302
    bulk = client.post("/orders/bulk", data={"action": "archive", "order_id": str(ids["order"])})
    assert bulk.status_code == 302
    for path in ("/customers/export.csv", "/products/export.csv", "/shipments/export/csv",
                 "/expenses/export/csv", "/reports/inventory.csv"):
        body = client.get(path).get_data(as_text=True)
        assert "huaj" not in body.lower() and "FOREIGN" not in body, path

    with app.app_context():
        order = db.session.get(Order, ids["order"])
        assert order.status == "delivered" and not order.archived
        assert db.session.get(Shipment, ids["shipment"]).status == "delivered"
        assert db.session.get(ReturnRecord, ids["return"]).restock_approved in (False, None)
        assert db.session.get(Notification, ids["notification"]).read_at is None
        assert db.session.get(SupportTicket, ids["ticket"]).status == "open"
        assert db.session.get(BusinessMembership, ids["membership"]).active
        assert db.session.get(Product, ids["product"]).stock_quantity == 5


def test_switching_to_a_foreign_workspace_is_refused(client, app):
    ids = foreign_business_objects(app)
    login(client)
    with app.app_context():
        foreign_business_id = db.session.get(Order, ids["order"]).business_id
    response = client.post(f"/auth/workspace/{foreign_business_id}")
    assert response.status_code in (403, 404)
    with client.session_transaction() as state:
        assert state.get("active_business_id") != foreign_business_id
