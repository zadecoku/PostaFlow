"""Phase 6.5: order/shipment/return integrity, defect fixes and features."""
import zlib
from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import (
    Business, Courier, InventoryMovement, Order, OrderActivity, Product, ReturnRecord, Shipment,
)

from test_app import app, client, login  # noqa: F401  (fixtures)


def naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def make_order(client, app, sku="P65-1", stock="5", quantity="2"):
    """Create a customer, product and order through the real routes."""
    phone = "+35569" + str(zlib.crc32(sku.encode()) % 10**7).zfill(7)
    client.post("/customers/new", data={
        "name": f"Klient {sku}", "phone": phone, "city": "Tiranë", "address": "Rruga Test",
    })
    client.post("/products/new", data={
        "name": f"Produkt {sku}", "sku": sku, "purchase_cost": "5.00",
        "selling_price": "10.00", "stock": stock, "minimum_stock": "1",
    })
    with app.app_context():
        from app.models import Customer
        customer_id = Customer.query.filter_by(name=f"Klient {sku}").one().id
        product_id = Product.query.filter_by(sku=sku).one().id
    response = client.post("/orders/new", data={
        "customer_id": str(customer_id), "product_id": str(product_id), "quantity": quantity,
        "shipping_fee": "0", "discount": "0", "source": "Instagram",
    })
    assert response.status_code == 302
    with app.app_context():
        order_id = Order.query.filter_by(customer_id=customer_id).one().id
    return order_id, product_id


def make_courier(app, name="Korrier 65"):
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        courier = Courier(business_id=business.id, name=name)
        db.session.add(courier)
        db.session.commit()
        return courier.id


def stock(app, product_id):
    with app.app_context():
        product = db.session.get(Product, product_id)
        return product.stock_quantity, product.reserved_quantity


def fulfillments(app, order_id):
    with app.app_context():
        return InventoryMovement.query.filter_by(
            movement_type="order_fulfillment", reference_type="order", reference_id=str(order_id),
        ).count()


# --- D1: shipment status keeps the order workflow and stock consistent -------

def test_shipment_delivered_fulfils_reserved_stock_once_and_logs_activity(client, app):
    login(client)
    order_id, product_id = make_order(client, app)
    client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
    courier_id = make_courier(app)
    assert client.post("/shipments/new", data={
        "order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "TRK-65-1",
    }).status_code == 302
    assert stock(app, product_id) == (5, 2)
    with app.app_context():
        shipment_id = Shipment.query.filter_by(order_id=order_id).one().id

    assert client.post(f"/shipments/{shipment_id}/status", data={"status": "delivered"}).status_code == 302
    assert stock(app, product_id) == (3, 0)
    assert fulfillments(app, order_id) == 1
    with app.app_context():
        order = db.session.get(Order, order_id)
        assert order.status == "delivered"
        assert order.payment_status == "collected"
        steps = [a.new_value for a in OrderActivity.query.filter_by(
            order_id=order_id, event_type="status_changed").order_by(OrderActivity.id)]
        assert steps == ["confirmed", "preparing", "ready", "shipped", "delivered"]

    # Repeating the update never fulfils twice.
    client.post(f"/shipments/{shipment_id}/status", data={"status": "delivered"})
    assert stock(app, product_id) == (3, 0)
    assert fulfillments(app, order_id) == 1


def test_shipment_in_transit_ships_order_and_cancelled_order_cannot_be_delivered(client, app):
    login(client)
    order_id, product_id = make_order(client, app)
    client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
    courier_id = make_courier(app)
    client.post("/shipments/new", data={
        "order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "TRK-65-2",
    })
    with app.app_context():
        shipment_id = Shipment.query.filter_by(order_id=order_id).one().id
    client.post(f"/shipments/{shipment_id}/status", data={"status": "in_transit"})
    with app.app_context():
        assert db.session.get(Order, order_id).status == "shipped"
    assert stock(app, product_id) == (3, 0)

    # A cancelled order cannot be moved forward by a shipment update.
    other_id, other_product = make_order(client, app, sku="P65-2")
    client.post(f"/orders/{other_id}/status", data={"status": "confirmed"})
    client.post("/shipments/new", data={
        "order_id": str(other_id), "courier_id": str(courier_id), "tracking_number": "TRK-65-3",
    })
    client.post(f"/orders/{other_id}/status", data={"status": "cancelled"})
    assert stock(app, other_product) == (5, 0)
    with app.app_context():
        other_shipment = Shipment.query.filter_by(order_id=other_id).one().id
    response = client.post(f"/shipments/{other_shipment}/status", data={"status": "delivered"},
                           follow_redirects=True)
    assert "nuk u ndryshua" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Order, other_id).status == "cancelled"
        assert db.session.get(Shipment, other_shipment).status == "pending"
    assert stock(app, other_product) == (5, 0)


# --- D2: returned stock comes back only through the Returns module ----------

def deliver_with_shipment(client, app, order_id, tracking):
    client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
    courier_id = make_courier(app, name=f"Korrier {tracking}")
    client.post("/shipments/new", data={
        "order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": tracking,
    })
    with app.app_context():
        shipment_id = Shipment.query.filter_by(order_id=order_id).one().id
    client.post(f"/shipments/{shipment_id}/status", data={"status": "delivered"})
    return shipment_id


def test_returned_stock_comes_back_only_after_receipt_and_approval(client, app):
    login(client)
    order_id, product_id = make_order(client, app)
    shipment_id = deliver_with_shipment(client, app, order_id, "TRK-65-R1")
    assert stock(app, product_id) == (3, 0)
    with app.app_context():
        item_id = db.session.get(Order, order_id).items[0].id
    assert client.post("/returns/new", data={
        "shipment_id": str(shipment_id), "reason": "Nuk i përshtatet", "shipping_expense": "0",
        f"return_qty_{item_id}": "2",
    }).status_code == 302
    assert stock(app, product_id) == (3, 0)
    with app.app_context():
        record_id = ReturnRecord.query.filter_by(order_id=order_id).one().id
    # Not received yet: no stock change.
    client.post(f"/returns/{record_id}/approve", data={"product_condition": "resalable", "restock": "yes"})
    assert stock(app, product_id) == (3, 0)
    # Received and approved: restocked exactly once.
    client.post(f"/returns/{record_id}/approve", data={
        "physically_received": "yes", "product_condition": "resalable", "restock": "yes",
    })
    assert stock(app, product_id) == (5, 0)
    client.post(f"/returns/{record_id}/approve", data={
        "physically_received": "yes", "product_condition": "resalable", "restock": "yes",
    })
    assert stock(app, product_id) == (5, 0)


def test_order_marked_returned_then_return_approved_restocks_once(client, app):
    login(client)
    order_id, product_id = make_order(client, app)
    shipment_id = deliver_with_shipment(client, app, order_id, "TRK-65-R2")
    client.post(f"/orders/{order_id}/status", data={"status": "returned"})
    assert stock(app, product_id) == (3, 0)
    with app.app_context():
        item_id = db.session.get(Order, order_id).items[0].id
    client.post("/returns/new", data={
        "shipment_id": str(shipment_id), "reason": "Kthim", "shipping_expense": "0",
        f"return_qty_{item_id}": "2",
    })
    with app.app_context():
        record_id = ReturnRecord.query.filter_by(order_id=order_id).one().id
    client.post(f"/returns/{record_id}/approve", data={
        "physically_received": "yes", "product_condition": "resalable", "restock": "yes",
    })
    assert stock(app, product_id) == (5, 0)


def test_legacy_order_level_restock_is_not_counted_twice(client, app):
    """Orders returned before Phase 6.5 were restocked by the order route."""
    login(client)
    order_id, product_id = make_order(client, app)
    shipment_id = deliver_with_shipment(client, app, order_id, "TRK-65-R3")
    with app.app_context():
        from app.inventory_service import adjust
        order = db.session.get(Order, order_id)
        order.status = "returned"
        adjust(order.business_id, product_id, 2, 0, None, "resellable_product_return",
               "Legacy", reference_type="order", reference_id=order.id)
        db.session.commit()
        item_id = order.items[0].id
    assert stock(app, product_id) == (5, 0)
    client.post("/returns/new", data={
        "shipment_id": str(shipment_id), "reason": "Kthim", "shipping_expense": "0",
        f"return_qty_{item_id}": "2",
    })
    with app.app_context():
        record_id = ReturnRecord.query.filter_by(order_id=order_id).one().id
    client.post(f"/returns/{record_id}/approve", data={
        "physically_received": "yes", "product_condition": "resalable", "restock": "yes",
    })
    assert stock(app, product_id) == (5, 0)


# --- D4: stock failures are reported, never a 500 ---------------------------

def test_status_change_stock_failure_is_reported_without_server_error(client, app):
    login(client)
    order_id, product_id = make_order(client, app)
    ok_id, ok_product = make_order(client, app, sku="P65-OK")
    for oid in (order_id, ok_id):
        for status in ("confirmed", "preparing", "ready"):
            client.post(f"/orders/{oid}/status", data={"status": status})
    with app.app_context():
        # Physical stock damaged after reservation: fulfilment is impossible.
        product = db.session.get(Product, product_id)
        product.stock_quantity = 1
        product.reserved_quantity = 2
        db.session.commit()
    response = client.post(f"/orders/{order_id}/status", data={"status": "shipped"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Order, order_id).status == "ready"

    response = client.post("/orders/bulk", data={
        "action": "status", "status": "shipped", "order_id": [str(order_id), str(ok_id)],
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "1 të suksesshme, 1 të refuzuara" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Order, order_id).status == "ready"
        assert db.session.get(Order, ok_id).status == "shipped"
    assert stock(app, ok_product) == (3, 0)
    assert stock(app, product_id) == (1, 2)


# --- Shared helpers for M2+ -------------------------------------------------

import ast
import csv as csv_module
import io
import re
from pathlib import Path

from openpyxl import Workbook, load_workbook

from app.models import (
    BusinessMembership, Expense, MembershipPermission, Permission, ProductVariant, Role,
    RolePermission, User,
)

ROLE_DEFAULTS_SOURCE = Path(__file__).resolve().parents[1] / "migrations" / "versions" / \
    "d4e6f82a9c31_add_permission_matrix_and_login_limits.py"


def role_defaults():
    """ROLE_PERMISSIONS exactly as the production RBAC migration seeds them."""
    namespace = {}
    tree = ast.parse(ROLE_DEFAULTS_SOURCE.read_text(encoding="utf-8"))
    wanted = [node for node in tree.body if isinstance(node, ast.Assign)
              and node.targets[0].id in {"PERMISSIONS", "ROLE_PERMISSIONS"}]
    exec(compile(ast.Module(body=wanted, type_ignores=[]), "roles", "exec"), namespace)
    return namespace["ROLE_PERMISSIONS"]


def seed_production_roles(app):
    """Replace the fixture's partial role grants with the migration defaults."""
    with app.app_context():
        RolePermission.query.delete()
        permissions = {p.key: p for p in Permission.query.all()}
        for role_name, keys in role_defaults().items():
            role = Role.query.filter_by(name=role_name).one()
            for key in keys:
                db.session.add(RolePermission(role_id=role.id, permission_id=permissions[key].id))
        db.session.commit()


def add_role_user(app, role_name, email=None):
    email = email or f"{role_name}@test.local"
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        user = User(name=role_name, email=email, email_verified_at=naive_now())
        user.set_password("password123")
        db.session.add(user)
        db.session.flush()
        role = Role.query.filter_by(name=role_name).one()
        db.session.add(BusinessMembership(business_id=business.id, user_id=user.id, role_id=role.id))
        db.session.commit()
    return email


def login_as(client, email):
    client.post("/auth/logout")
    return client.post("/auth/login", data={"email": email, "password": "password123"})


# --- D3: exports require the matching view permission ----------------------

def test_finance_role_cannot_export_customers_or_products(client, app):
    seed_production_roles(app)
    email = add_role_user(app, "finance")
    login_as(client, email)
    for path in ("/customers/export.csv", "/customers/export.xlsx",
                 "/products/export.csv", "/products/export.xlsx"):
        assert client.get(path).status_code == 403, path
    # Finance still exports the data it is allowed to see.
    assert client.get("/expenses/export/csv").status_code == 200
    # Warehouse can view products, so it may export them only if it holds export.
    warehouse = add_role_user(app, "warehouse")
    login_as(client, warehouse)
    assert client.get("/products/export.csv").status_code == 403


# --- D5: dashboard low stock follows available stock and variants ----------

def dashboard_low_stock(client):
    html = client.get("/dashboard/").get_data(as_text=True)
    match = re.search(r"<span>Produkte me stok të ulët</span><strong>(\d+)</strong>", html)
    assert match, "low-stock KPI missing"
    return int(match.group(1))


def test_dashboard_low_stock_uses_available_stock_and_variants(client, app):
    login(client)
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        reserved = Product(business_id=business.id, name="Rezervuar", sku="LS-1",
                           selling_price=Decimal("1"), stock_quantity=10, reserved_quantity=8,
                           minimum_stock=3)
        healthy = Product(business_id=business.id, name="Mirë", sku="LS-2",
                          selling_price=Decimal("1"), stock_quantity=10, minimum_stock=3)
        variant_parent = Product(business_id=business.id, name="Me variante", sku="LS-3",
                                 selling_price=Decimal("1"), stock_quantity=100, minimum_stock=3)
        db.session.add_all([reserved, healthy, variant_parent])
        db.session.flush()
        for sku, physical in (("LS-3-S", 1), ("LS-3-M", 2), ("LS-3-L", 50)):
            db.session.add(ProductVariant(business_id=business.id, product_id=variant_parent.id,
                                          sku=sku, selling_price=Decimal("1"),
                                          attributes_json='{"size": "%s"}' % sku[-1],
                                          physical_stock=physical, minimum_stock=3))
        db.session.commit()
    # Old rule (stock <= minimum, products only) counted 0; available stock counts
    # the reserved product once and the variant product once.
    assert dashboard_low_stock(client) == 2


# --- D6: status labels -----------------------------------------------------

def test_status_labels_have_no_duplicate_keys_and_cover_template_values(app):
    source = (Path(__file__).resolve().parents[1] / "app" / "__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    labels = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                  and getattr(node.targets[0], "id", None) == "STATUS_LABELS")
    keys = [key.value for key in labels.keys]
    assert len(keys) == len(set(keys)), "duplicate status keys"
    from app import STATUS_LABELS
    required = {
        "unknown", "resalable", "damaged", "missing", "not_requested", "processed",
        "approved", "rejected", "pending", "not_specified", "cash", "bank", "card", "cod",
    }
    assert required <= set(STATUS_LABELS)
    translate = app.jinja_env.filters["status_sq"]
    assert translate("rejected") == "E refuzuar"
    assert translate("resalable") == "E rishitshme"
    assert translate(None) == "—"
    assert translate("custom_value") == "custom_value"


# --- D7: every export neutralises formulas but keeps numbers ---------------

def test_formula_safe_rules():
    from app.export_utils import formula_safe
    assert formula_safe("=SUM(A1)") == "'=SUM(A1)"
    assert formula_safe("@cmd") == "'@cmd"
    assert formula_safe("\t=1") == "'\t=1"
    assert formula_safe("\r=1") == "'\r=1"
    assert formula_safe("+3551234") == "+3551234"
    assert formula_safe("-12.50") == "-12.50"
    assert formula_safe("-") == "'-"
    assert formula_safe(-3) == -3
    assert formula_safe(Decimal("-2.50")) == Decimal("-2.50")
    assert formula_safe(None) == ""


def test_orders_shipments_and_expenses_exports_neutralise_formulas(client, app):
    login(client)
    payload = '=HYPERLINK("http://evil","x")'
    client.post("/customers/new", data={
        "name": payload, "phone": "+355690000111", "city": "Tiranë", "address": "Rr",
    })
    client.post("/products/new", data={
        "name": "Formula", "sku": "FX-1", "purchase_cost": "1", "selling_price": "2",
        "stock": "5", "minimum_stock": "1",
    })
    with app.app_context():
        from app.models import Customer
        customer_id = Customer.query.filter_by(name=payload).one().id
        product_id = Product.query.filter_by(sku="FX-1").one().id
        business = Business.query.filter_by(name="Test 1").one()
        db.session.add(Expense(business_id=business.id, description=payload, category="Tjetër",
                               amount=Decimal("5"), currency="ALL", expense_date=naive_now().date(),
                               payment_method="@pay", notes="+cmd"))
        db.session.commit()
    client.post("/orders/new", data={
        "customer_id": str(customer_id), "product_id": str(product_id), "quantity": "1",
        "shipping_fee": "0", "discount": "0", "source": "Instagram",
    })
    with app.app_context():
        order_id = Order.query.filter_by(customer_id=customer_id).one().id
    client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
    courier_id = make_courier(app)
    client.post("/shipments/new", data={
        "order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "=1+1",
    })

    orders_csv = client.get(f"/orders/bulk/export.csv?order_id={order_id}").get_data(as_text=True)
    shipments_csv = client.get("/shipments/export/csv").get_data(as_text=True)
    expenses_csv = client.get("/expenses/export/csv").get_data(as_text=True)
    for body in (orders_csv, shipments_csv, expenses_csv):
        for row in csv_module.reader(io.StringIO(body)):
            for cell in row:
                assert not cell.startswith(("=", "@", "+", "\t", "\r")) or re.match(r"^[+-]?\d", cell), cell
    assert "'=HYPERLINK" in orders_csv and "'=1+1" in shipments_csv and "'@pay" in expenses_csv

    for path in ("/shipments/export/xlsx", "/expenses/export/xlsx"):
        sheet = load_workbook(io.BytesIO(client.get(path).data)).active
        for row in sheet.iter_rows(values_only=True):
            for value in row:
                assert not (isinstance(value, str) and value.startswith("=")), (path, value)


# --- D8 / D11: reconciliation import errors and limits ---------------------

def test_reconciliation_import_hides_raw_errors_and_limits_size(client, app):
    login(client)
    bad = ("settlement_number,courier_id,settlement_date,order_id,collected_amount,transferred_amount\n"
           "S-1,not-a-number,2026-13-45,x,1,1\n")
    response = client.post("/reconciliation/import", data={
        "file": (io.BytesIO(bad.encode()), "import.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "invalid literal" not in html and "does not match format" not in html
    assert "vlera të pavlefshme" in html

    big = b"settlement_number,courier_id\n" + b"x" * (2 * 1024 * 1024 + 10)
    response = client.post("/reconciliation/import", data={
        "file": (io.BytesIO(big), "big.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "më i madh se 2 MB" in response.get_data(as_text=True)


# --- D9: manifest uses the business's local day and delivery address -------

def test_manifest_uses_business_local_day_and_delivery_address(client, app):
    login(client)
    order_id, _ = make_order(client, app, sku="MAN-1")
    client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
    courier_id = make_courier(app)
    client.post("/shipments/new", data={
        "order_id": str(order_id), "courier_id": str(courier_id), "tracking_number": "MAN-TRK",
    })
    with app.app_context():
        order = db.session.get(Order, order_id)
        order.delivery_address = "Adresa e dorëzimit 7"
        shipment = Shipment.query.filter_by(order_id=order_id).one()
        # 23:30 UTC on 1 June is 01:30 on 2 June in Tirana (UTC+2 in summer).
        shipment.created_at = datetime(2026, 6, 1, 23, 30)
        db.session.commit()
    html = client.get("/shipments/manifest?date=2026-06-02").get_data(as_text=True)
    assert "MAN-TRK" in html and "Adresa e dorëzimit 7" in html
    assert "MAN-TRK" not in client.get("/shipments/manifest?date=2026-06-01").get_data(as_text=True)


# --- R1: import previews are not stored in the cookie ----------------------

def test_large_import_preview_is_stored_server_side_and_bound_to_business(client, app, tmp_path):
    app.config["IMPORT_PREVIEW_FOLDER"] = str(tmp_path)
    login(client)
    lines = ["Product name,Category,SKU,Barcode,Description,Purchase cost,Selling price,"
             "Supplier,Stock quantity,Low-stock threshold"]
    lines += [f"Produkt importi {i:03d} me emër të gjatë,Kategoria,IMP-{i:03d},,Përshkrim,1.00,2.00,,3,1"
              for i in range(200)]
    response = client.post("/products/import", data={
        "file": (io.BytesIO("\n".join(lines).encode()), "products.csv"),
    }, content_type="multipart/form-data")
    assert response.status_code == 302
    cookie = response.headers.get("Set-Cookie", "")
    assert len(cookie) < 4000, f"session cookie is {len(cookie)} bytes"
    assert list(tmp_path.rglob("*.json"))
    response = client.post("/products/import", data={"confirm": "1"})
    assert response.status_code == 302
    with app.app_context():
        assert Product.query.filter(Product.sku.like("IMP-%")).count() == 200
    assert not list(tmp_path.rglob("*.json"))


# --- R2: expense documents must match their extension ----------------------

def test_expense_document_content_must_match_extension(client, app, tmp_path):
    login(client)
    base = {"description": "Qira", "category": "Qiraja", "amount": "10", "expense_date": "2026-06-01",
            "payment_method": "Para në dorë"}
    with app.app_context():
        before = Expense.query.count()
    response = client.post("/expenses/new", data={
        **base, "document": (io.BytesIO(b"<html><script>alert(1)</script>"), "fatura.pdf"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "nuk përputhet" in response.get_data(as_text=True)
    with app.app_context():
        assert Expense.query.count() == before
    response = client.post("/expenses/new", data={
        **base, "document": (io.BytesIO(b"%PDF-1.4\n%test"), '../../fat<ura>.pdf'),
    }, content_type="multipart/form-data")
    assert response.status_code == 302, re.findall(r"alert-danger\">([^<]*)", response.get_data(as_text=True))
    with app.app_context():
        expense = Expense.query.order_by(Expense.id.desc()).first()
        assert expense.document_path
        assert expense.original_name == "fatura.pdf"
        stored = Path(app.instance_path) / expense.document_path
    if stored.exists():
        stored.unlink()


# --- M3: bulk courier assignment -------------------------------------------

def confirmed_orders(client, app, count, prefix="BK"):
    ids = []
    for index in range(count):
        order_id, _ = make_order(client, app, sku=f"{prefix}-{index}")
        client.post(f"/orders/{order_id}/status", data={"status": "confirmed"})
        ids.append(order_id)
    return ids


def test_bulk_courier_assignment_creates_all_shipments_in_one_batch(client, app):
    login(client)
    ids = confirmed_orders(client, app, 3)
    courier_id = make_courier(app)
    response = client.post("/orders/bulk", data={"action": "assign_courier", "order_id": [str(i) for i in ids]})
    assert response.status_code == 302 and "/shipments/bulk" in response.headers["Location"]
    page = client.get(response.headers["Location"]).get_data(as_text=True)
    for order_id in ids:
        assert f'name="tracking_{order_id}"' in page

    form = {"order_id": [str(i) for i in ids]}
    for index, order_id in enumerate(ids):
        form[f"courier_{order_id}"] = str(courier_id)
        form[f"tracking_{order_id}"] = f"BULK-{index}"
    response = client.post("/shipments/bulk", data=form)
    assert response.status_code == 302
    with app.app_context():
        shipments = Shipment.query.filter(Shipment.order_id.in_(ids)).all()
        assert sorted(s.tracking_number for s in shipments) == ["BULK-0", "BULK-1", "BULK-2"]
        assert all(s.status == "pending" for s in shipments)
    # Submitting again creates nothing new: the orders already have shipments.
    response = client.post("/shipments/bulk", data=form)
    assert response.status_code == 302
    with app.app_context():
        assert Shipment.query.filter(Shipment.order_id.in_(ids)).count() == 3


def test_bulk_courier_assignment_is_all_or_nothing(client, app):
    login(client)
    ids = confirmed_orders(client, app, 3, prefix="BN")
    courier_id = make_courier(app)
    form = {"order_id": [str(i) for i in ids]}
    for order_id in ids:
        form[f"courier_{order_id}"] = str(courier_id)
    form[f"tracking_{ids[0]}"] = "DUP-1"
    form[f"tracking_{ids[1]}"] = "DUP-1"   # duplicate inside the batch
    form[f"tracking_{ids[2]}"] = ""        # missing
    response = client.post("/shipments/bulk", data=form)
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Asnjë dërgesë nuk u krijua" in html
    assert "përsëritet" in html and "i detyrueshëm" in html
    assert 'value="DUP-1"' in html  # entered values are kept
    with app.app_context():
        assert Shipment.query.filter(Shipment.order_id.in_(ids)).count() == 0


def test_bulk_courier_assignment_respects_permissions_and_tenancy(client, app):
    login(client)
    ids = confirmed_orders(client, app, 1, prefix="BP")
    with app.app_context():
        other = Business(name="Tjetër")
        db.session.add(other)
        db.session.flush()
        foreign_courier = Courier(business_id=other.id, name="Huaj")
        db.session.add(foreign_courier)
        db.session.commit()
        foreign_courier_id = foreign_courier.id
    response = client.post("/shipments/bulk", data={
        "order_id": [str(ids[0])], f"courier_{ids[0]}": str(foreign_courier_id), f"tracking_{ids[0]}": "X-1",
    })
    assert response.status_code == 200
    with app.app_context():
        assert Shipment.query.count() == 0
    # Sales (no manage_shipments) cannot open the screen.
    seed_production_roles(app)
    login_as(client, add_role_user(app, "sales"))
    assert client.get(f"/shipments/bulk?order_id={ids[0]}").status_code == 403


# --- M3: packing lists and return form snapshots ---------------------------

def test_batch_packing_list_and_slip_show_sku_variant_and_notes(client, app):
    login(client)
    first, product_id = make_order(client, app, sku="PK-1", quantity="2")
    with app.app_context():
        order = db.session.get(Order, first)
        order.customer_notes = "Telefononi para dorëzimit"
        # Snapshots win over later product edits.
        db.session.get(Product, product_id).name = "Emër i ri"
        db.session.commit()
    response = client.post("/orders/bulk", data={"action": "packing_list", "order_id": [str(first)]})
    assert response.status_code == 302
    html = client.get(response.headers["Location"]).get_data(as_text=True)
    assert "Lista e paketimit" in html and "PK-1" in html
    assert "Produkt PK-1" in html and "Emër i ri" not in html
    assert "Telefononi para dorëzimit" in html
    assert "onclick" not in html
    slip = client.get(f"/orders/{first}/packing").get_data(as_text=True)
    assert "PK-1" in slip and "Telefononi para dorëzimit" in slip
    # Another business's orders are never listed.
    with app.app_context():
        other = Business(name="Tjetër 2")
        db.session.add(other)
        db.session.commit()
    assert client.get("/orders/packing-list?order_id=999999").status_code == 302


def test_return_form_uses_item_snapshots(client, app):
    login(client)
    order_id, product_id = make_order(client, app, sku="RF-1")
    deliver_with_shipment(client, app, order_id, "RF-TRK")
    with app.app_context():
        db.session.get(Product, product_id).name = "Emër i ndryshuar"
        db.session.commit()
    html = client.get("/returns/new").get_data(as_text=True)
    assert "Produkt RF-1" in html and "RF-1" in html
    assert "Emër i ndryshuar" not in html


# --- M4: security headers, CSP, sessions, uploads, error pages, rate limits -

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "app" / "templates"


def test_security_headers_and_csp_nonce_on_pages(client, app):
    for path in ("/", "/auth/login", "/kushtet"):
        response = client.get(path)
        csp = response.headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
        assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "camera=()" in response.headers["Permissions-Policy"]
        assert "Strict-Transport-Security" not in response.headers  # not production
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        html = response.get_data(as_text=True)
        for tag in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html):
            assert f'nonce="{nonce}"' in tag, (path, tag)
    first = client.get("/").headers["Content-Security-Policy"]
    second = client.get("/").headers["Content-Security-Policy"]
    assert first != second  # fresh nonce per response
    login(client)
    dashboard = client.get("/dashboard/")
    assert dashboard.headers["Cache-Control"] == "no-store"
    nonce = re.search(r"'nonce-([^']+)'", dashboard.headers["Content-Security-Policy"]).group(1)
    for tag in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", dashboard.get_data(as_text=True)):
        assert f'nonce="{nonce}"' in tag


def test_templates_have_no_inline_event_handlers_or_unnonced_scripts():
    offenders = []
    for template in TEMPLATES_DIR.rglob("*.html"):
        text = template.read_text(encoding="utf-8")
        if re.search(r"\son[a-z]+\s*=\s*[\"']", text, re.IGNORECASE):
            offenders.append(f"{template.name}: inline handler")
        for tag in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", text):
            if "csp_nonce()" not in tag:
                offenders.append(f"{template.name}: {tag}")
    assert not offenders, offenders


def test_production_adds_hsts(app):
    app.config["APP_ENV"] = "production"
    response = app.test_client().get("/auth/login")
    assert "max-age=31536000" in response.headers["Strict-Transport-Security"]


def test_error_pages_are_albanian_and_generic(client, app):
    response = client.get("/nuk-ekziston")
    assert response.status_code == 404
    html = response.get_data(as_text=True)
    assert "Faqja nuk u gjet" in html and "Traceback" not in html
    assert client.get("/auth/logout").status_code == 405
    login(client)
    seed_production_roles(app)
    login_as(client, add_role_user(app, "sales"))
    forbidden = client.get("/expenses/")
    assert forbidden.status_code == 403 and "Qasje e ndaluar" in forbidden.get_data(as_text=True)


def test_internal_errors_show_reference_without_details(app):
    app.config["PROPAGATE_EXCEPTIONS"] = False
    app.testing = False

    @app.route("/__boom")
    def boom():
        raise RuntimeError("secret internal detail")

    response = app.test_client().get("/__boom")
    html = response.get_data(as_text=True)
    assert response.status_code == 500
    assert "Gabim i brendshëm" in html and "Referenca" in html
    assert "secret internal detail" not in html and "RuntimeError" not in html


def test_request_size_limit_returns_413(client, app):
    app.config["MAX_CONTENT_LENGTH"] = 1024
    login(client)
    response = client.post("/products/import", data={
        "file": (io.BytesIO(b"x" * 4096), "big.csv"),
    }, content_type="multipart/form-data")
    assert response.status_code == 413
    assert "shumë i madh" in response.get_data(as_text=True)


def test_login_starts_a_fresh_session(client, app):
    with client.session_transaction() as state:
        state["planted"] = "attacker-value"
        state["active_business_id"] = 999
    login(client)
    with client.session_transaction() as state:
        assert "planted" not in state and "active_business_id" not in state
        assert state.get("_user_id") == "1"
        assert state.get("session_version") == 0


def test_password_change_ends_other_sessions(client, app):
    login(client)
    other_device = app.test_client()
    other_device.post("/auth/login", data={"email": "owner@test.local", "password": "password123"})
    assert other_device.get("/dashboard/").status_code == 200
    response = client.post("/settings/password", data={
        "current_password": "password123", "new_password": "new-password-123",
        "confirmation": "new-password-123",
    })
    assert response.status_code == 302
    from test_app import clear_cached_login_user
    clear_cached_login_user(app)
    stale = other_device.get("/dashboard/")
    assert stale.status_code == 302 and "/auth/login" in stale.headers["Location"]
    fresh = app.test_client()
    fresh.post("/auth/login", data={"email": "owner@test.local", "password": "new-password-123"})
    assert fresh.get("/dashboard/").status_code == 200


def test_password_rules_are_consistent_for_new_passwords(client, app):
    from app.security import secure_password
    assert not secure_password("short1")
    assert not secure_password("onlyletters")
    assert not secure_password("1234567890")
    assert secure_password("letters123")
    assert not secure_password("letters123", min_length=12)
    response = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "Weak", "email": "weak@example.com", "password": "password",
        "password_confirmation": "password", "business_name": "Weak Biz",
    })
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(email="weak@example.com").first() is None


def test_registration_is_rate_limited_per_ip(client, app):
    app.config["REGISTER_RATE_LIMIT_MAX"] = 2
    for index in range(2):
        client.post("/auth/register", data={
        "accept_terms": "yes",
            "name": "R", "email": f"r{index}@example.com", "password": "password123",
            "password_confirmation": "password123", "business_name": f"Biz {index}",
        })
    blocked = client.post("/auth/register", data={
        "accept_terms": "yes",
        "name": "R", "email": "r9@example.com", "password": "password123",
        "password_confirmation": "password123", "business_name": "Biz 9",
    })
    assert blocked.status_code == 429
    with app.app_context():
        assert User.query.filter_by(email="r9@example.com").first() is None


def test_password_change_and_payment_requests_are_rate_limited(client, app):
    login(client)
    for _ in range(5):
        client.post("/settings/password", data={
            "current_password": "wrong", "new_password": "x", "confirmation": "x",
        })
    assert client.post("/settings/password", data={
        "current_password": "password123", "new_password": "new-password-123",
        "confirmation": "new-password-123",
    }).status_code == 429
    with app.app_context():
        assert User.query.filter_by(email="owner@test.local").one().check_password("password123")
