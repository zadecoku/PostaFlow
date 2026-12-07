import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from app import create_app
from app.extensions import db
from app.models import (
    Business, Role, User, BusinessMembership, Customer, Product, Order, OrderItem
)
from app.models import BusinessSubscription, SubscriptionPlan
from app.notification_service import ensure_business_settings
from app.subscriptions.service import create_trial_subscription, effective_subscription_status


app = create_app()
with app.app_context():
    if not app.config["DEMO_MODE"]:
        raise SystemExit("Demo seeding is disabled. Set DEMO_MODE=true explicitly for a demo environment.")
    roles = {}
    for role_name in ("owner", "manager", "employee"):
        role = Role.query.filter_by(name=role_name).first()
        if not role:
            role = Role(name=role_name)
            db.session.add(role)
        roles[role_name] = role

    demo_user = User.query.filter_by(email="demo@postaflow.local").first()
    if demo_user:
        membership = BusinessMembership.query.filter_by(user_id=demo_user.id).first()
        if not membership:
            raise SystemExit("Demo user exists without a business membership; refusing to alter the account.")
        business = membership.business
        print("Extending the dedicated demo account with missing sample records only.")
    else:
        business = Business(name="Butiku Elegance", category="Veshje", currency="ALL", phone="+355 69 123 4567")
        db.session.add(business)
        db.session.flush()
        demo_user = User(name="Arben Demo", email="demo@postaflow.local")
        demo_user.set_password("demo1234")
        demo_user.email_verified_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.add(demo_user)
        db.session.flush()
        db.session.add(BusinessMembership(business_id=business.id, user_id=demo_user.id, role=roles["owner"]))
        db.session.flush()

    # Every real business gets a settings row on first use; the demo one too.
    ensure_business_settings(business)
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    if subscription is None:
        create_trial_subscription(business.id, actor_user_id=demo_user.id)
    elif effective_subscription_status(subscription) == "expired":
        trial_plan = SubscriptionPlan.query.filter_by(key="trial").first()
        if trial_plan is None:
            raise SystemExit("Demo subscription plan 'trial' is missing.")
        if subscription.plan_id != trial_plan.id:
            subscription.plan_id = trial_plan.id
        subscription.status = "trialing"
        subscription.trial_started_at = datetime.now(timezone.utc).replace(tzinfo=None)
        subscription.trial_ends_at = subscription.trial_started_at + timedelta(days=14)
        subscription.updated_at = subscription.trial_started_at

    customer_specs = [
        ("Elena Kola", "+355 69 111 2233", "Tiranë", "Rruga Myslym Shyri"),
        ("Dritan Hoxha", "+355 68 222 3344", "Durrës", "L. 1, Bulevardi Kryesor"),
        ("Sara Leka", "+355 67 333 4455", "Vlorë", "Rruga Skënderbeu"),
        ("Ina Meta", "+355 69 444 5566", "Elbasan", "Rruga 28 Nëntori"),
        ("Klea Dervishi", "+355 68 555 6677", "Shkodër", "Rruga Kole Idromeno"),
        ("Ardit Basha", "+355 67 666 7788", "Fier", "Lagjja 1 Maj"),
        ("Mira Lleshi", "+355 69 777 8899", "Korçë", "Bulevardi Republika"),
        ("Enea Gjoni", "+355 68 888 9900", "Berat", "Rruga Antipatrea"),
    ]
    customers = []
    for name, phone, city, address in customer_specs:
        customer = Customer.query.filter_by(business_id=business.id, phone=phone).first()
        if not customer:
            customer = Customer(business_id=business.id, name=name, phone=phone, city=city, address=address)
            db.session.add(customer)
        customers.append(customer)

    product_specs = [
        ("Fustan Linda", "FL-001", "1800", "4500", 12, 3),
        ("Xhinse Modern", "XH-002", "2200", "3900", 2, 4),
        ("Çantë e zezë", "CZ-003", "1200", "2800", 8, 2),
        ("Bluzë lino", "BL-004", "900", "2100", 17, 5),
        ("Xhaketë urban", "XU-005", "3200", "6900", 6, 2),
        ("Atlete City", "AC-006", "2800", "5200", 9, 3),
        ("Shall i butë", "SH-007", "500", "1400", 24, 6),
        ("Portofol klasik", "PK-008", "750", "1900", 4, 4),
    ]
    products = []
    for name, sku, cost, price, stock, minimum in product_specs:
        product = Product.query.filter_by(business_id=business.id, sku=sku).first()
        if not product:
            product = Product(
                business_id=business.id, name=name, sku=sku,
                purchase_cost=Decimal(cost), selling_price=Decimal(price),
                stock_quantity=stock, minimum_stock=minimum,
            )
            db.session.add(product)
        products.append(product)
    db.session.flush()

    statuses = [
        "delivered", "delivered", "shipped", "delivered", "returned", "confirmed",
        "delivered", "new", "preparing", "delivered", "cancelled", "delivered",
        "ready", "delivered", "shipped", "returned", "delivered", "confirmed",
        "delivered", "preparing", "new", "delivered", "shipped", "delivered",
        "cancelled", "delivered", "ready", "returned", "delivered", "confirmed",
    ]
    sources = ["Instagram", "Facebook", "TikTok", "WhatsApp", "Telefon"]
    now = datetime.now(timezone.utc)
    added_orders = 0
    for index, status in enumerate(statuses):
        order_number = f"PF-DEMO-{index + 1:04d}"
        if Order.query.filter_by(business_id=business.id, order_number=order_number).first():
            continue
        product = products[index % len(products)]
        customer = customers[index % len(customers)]
        quantity = 1 + (index % 2)
        shipping_fee = Decimal("300")
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number=order_number,
            status=status,
            source=sources[index % len(sources)],
            payment_status="collected" if status == "delivered" else "pending",
            shipping_fee=shipping_fee,
            total=product.selling_price * quantity + shipping_fee,
            created_at=now - timedelta(days=(index * 7) % 60, hours=index % 12),
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=quantity,
            unit_price_snapshot=product.selling_price,
            unit_cost_snapshot=product.purchase_cost,
        ))
        added_orders += 1
    db.session.commit()
    print(f"Demo data ready: {len(customers)} customers, {len(products)} products, {added_orders} new historical orders.")
