from datetime import datetime, timezone
from decimal import Decimal
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from .extensions import db


class Business(db.Model):
    __tablename__ = "businesses"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(80), nullable=False, default="Tjetër")
    currency = db.Column(db.String(3), nullable=False, default="ALL")
    phone = db.Column(db.String(32))
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    settings = db.relationship("BusinessSettings", uselist=False, back_populates="business")
    subscription = db.relationship("BusinessSubscription", uselist=False, back_populates="business")


class BusinessSettings(db.Model):
    __tablename__ = "business_settings"
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), primary_key=True)
    address = db.Column(db.String(255))
    contact_email = db.Column(db.String(255))
    logo_path = db.Column(db.String(255))
    timezone = db.Column(db.String(64), nullable=False, default="Europe/Tirane")
    default_courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"))
    onboarding_dismissed_at = db.Column(db.DateTime)
    notifications_scanned_at = db.Column(db.DateTime)
    business = db.relationship("Business", back_populates="settings")
    default_courier = db.relationship("Courier")


class Role(db.Model):
    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(40), unique=True, nullable=False)


class BusinessMembership(db.Model):
    __tablename__ = "business_memberships"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    business = db.relationship("Business")
    user = db.relationship("User", back_populates="memberships")
    role = db.relationship("Role")
    __table_args__ = (db.UniqueConstraint("business_id", "user_id", name="uq_membership_business_user"),)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    platform_admin = db.Column(db.Boolean, nullable=False, default=False)
    email_verified_at = db.Column(db.DateTime)
    # Incremented on password change/reset; sessions carrying an older value
    # are rejected (ends every other signed-in session).
    session_version = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    memberships = db.relationship("BusinessMembership", back_populates="user")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_super_admin(self):
        return self.platform_admin


class Customer(db.Model):
    __tablename__ = "customers"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    phone = db.Column(db.String(32), nullable=False)
    alternate_phone = db.Column(db.String(32))
    phone_normalized = db.Column(db.String(32), index=True)
    email = db.Column(db.String(255), index=True)
    city = db.Column(db.String(80), nullable=False)
    address = db.Column(db.String(255), nullable=False)
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    business = db.relationship("Business")


class ProductCategory(db.Model):
    __tablename__ = "product_categories"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (db.UniqueConstraint("business_id", "name", name="uq_category_business_name"),)


class Supplier(db.Model):
    __tablename__ = "suppliers"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    company_name = db.Column(db.String(160))
    contact_person = db.Column(db.String(120))
    phone = db.Column(db.String(32))
    email = db.Column(db.String(255))
    country = db.Column(db.String(80))
    city = db.Column(db.String(80))
    address = db.Column(db.String(255))
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (db.UniqueConstraint("business_id", "name", name="uq_supplier_business_name"),)


class Product(db.Model):
    __tablename__ = "products"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    sku = db.Column(db.String(64), nullable=False)
    barcode = db.Column(db.String(64), index=True)
    description = db.Column(db.Text)
    category_id = db.Column(db.Integer, db.ForeignKey("product_categories.id"), index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.id"), index=True)
    image_path = db.Column(db.String(255))
    purchase_cost = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    selling_price = db.Column(db.Numeric(12, 2), nullable=False)
    stock_quantity = db.Column(db.Integer, nullable=False, default=0)
    reserved_quantity = db.Column(db.Integer, nullable=False, default=0)
    minimum_stock = db.Column(db.Integer, nullable=False, default=5)
    active = db.Column(db.Boolean, nullable=False, default=True)
    category = db.relationship("ProductCategory")
    supplier = db.relationship("Supplier")
    __table_args__ = (db.UniqueConstraint("business_id", "sku", name="uq_product_business_sku"),)


class ProductVariant(db.Model):
    __tablename__ = "product_variants"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False, index=True)
    sku = db.Column(db.String(64))
    barcode = db.Column(db.String(64), index=True)
    attributes_json = db.Column(db.Text, nullable=False, default="{}")
    purchase_cost = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    selling_price = db.Column(db.Numeric(12, 2), nullable=False)
    physical_stock = db.Column(db.Integer, nullable=False, default=0)
    reserved_stock = db.Column(db.Integer, nullable=False, default=0)
    minimum_stock = db.Column(db.Integer, nullable=False, default=5)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    product = db.relationship("Product", backref=db.backref("variants", lazy="select"))
    __table_args__ = (
        db.UniqueConstraint("business_id", "sku", name="uq_variant_business_sku"),
        db.UniqueConstraint("product_id", "attributes_json", name="uq_variant_product_attributes"),
    )


class InventoryMovement(db.Model):
    __tablename__ = "inventory_movements"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    quantity_change = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(120), nullable=False)
    variant_id = db.Column(db.Integer, db.ForeignKey("product_variants.id"), index=True)
    movement_type = db.Column(db.String(40), nullable=False, default="manual_adjustment")
    quantity = db.Column(db.Integer)
    previous_physical = db.Column(db.Integer)
    new_physical = db.Column(db.Integer)
    previous_reserved = db.Column(db.Integer)
    new_reserved = db.Column(db.Integer)
    reference_type = db.Column(db.String(40))
    reference_id = db.Column(db.String(64))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    product = db.relationship("Product")


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    order_number = db.Column(db.String(32), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="new")
    source = db.Column(db.String(32), nullable=False, default="Website")
    payment_status = db.Column(db.String(32), nullable=False, default="pending")
    shipping_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    discount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    total = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    notes = db.Column(db.Text)
    customer_notes = db.Column(db.Text)
    delivery_address = db.Column(db.String(255))
    contact_phone = db.Column(db.String(32))
    contact_email = db.Column(db.String(255))
    payment_method = db.Column(db.String(32), nullable=False, default="not_specified")
    responsible_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    edit_version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    customer = db.relationship("Customer")
    responsible_user = db.relationship("User")
    items = db.relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    activities = db.relationship("OrderActivity", back_populates="order", cascade="all, delete-orphan")
    __table_args__ = (db.UniqueConstraint("business_id", "order_number", name="uq_order_business_number"),)


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    variant_id = db.Column(db.Integer, db.ForeignKey("product_variants.id"), index=True)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price_snapshot = db.Column(db.Numeric(12, 2), nullable=False)
    unit_cost_snapshot = db.Column(db.Numeric(12, 2), nullable=False)
    product_name_snapshot = db.Column(db.String(160))
    variant_attributes_snapshot = db.Column(db.Text)
    sku_snapshot = db.Column(db.String(64))
    discount_snapshot = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    order = db.relationship("Order", back_populates="items")
    product = db.relationship("Product")


class OrderActivity(db.Model):
    __tablename__ = "order_activity"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    event_type = db.Column(db.String(40), nullable=False, index=True)
    previous_value = db.Column(db.Text)
    new_value = db.Column(db.Text)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    reason = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    order = db.relationship("Order", back_populates="activities")


class Courier(db.Model):
    __tablename__ = "couriers"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    contact_name = db.Column(db.String(120))
    phone = db.Column(db.String(32))
    email = db.Column(db.String(255))
    address = db.Column(db.String(255))
    active = db.Column(db.Boolean, nullable=False, default=True)
    default_delivery_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    default_return_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    commission_percent = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("0"))
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (db.UniqueConstraint("business_id", "name", name="uq_courier_business_name"),)


class CourierTariff(db.Model):
    __tablename__ = "courier_tariffs"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"), nullable=False, index=True)
    city = db.Column(db.String(80), nullable=False)
    delivery_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    return_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    active = db.Column(db.Boolean, nullable=False, default=True)
    courier = db.relationship("Courier")
    __table_args__ = (db.UniqueConstraint("business_id", "courier_id", "city", name="uq_courier_tariff"),)


class Shipment(db.Model):
    __tablename__ = "shipments"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"), nullable=False, index=True)
    tracking_number = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="pending")
    shipped_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    order = db.relationship("Order")
    courier = db.relationship("Courier")
    history = db.relationship("ShipmentHistory", back_populates="shipment", cascade="all, delete-orphan")
    __table_args__ = (
        db.UniqueConstraint("business_id", "order_id", name="uq_shipment_business_order"),
        db.UniqueConstraint("business_id", "courier_id", "tracking_number", name="uq_shipment_courier_tracking"),
    )


class ShipmentHistory(db.Model):
    __tablename__ = "shipment_history"
    id = db.Column(db.Integer, primary_key=True)
    shipment_id = db.Column(db.Integer, db.ForeignKey("shipments.id"), nullable=False, index=True)
    status = db.Column(db.String(32), nullable=False)
    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    shipment = db.relationship("Shipment", back_populates="history")


class CourierSettlement(db.Model):
    __tablename__ = "courier_settlements"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"), nullable=False, index=True)
    settlement_number = db.Column(db.String(64), nullable=False)
    settlement_date = db.Column(db.Date, nullable=False)
    expected_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    collected_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    transferred_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    commission_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    shipping_deductions = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    other_deductions = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    discrepancy_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    status = db.Column(db.String(32), nullable=False, default="draft")
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    courier = db.relationship("Courier")
    items = db.relationship("SettlementItem", back_populates="settlement", cascade="all, delete-orphan")
    __table_args__ = (db.UniqueConstraint("business_id", "settlement_number", name="uq_settlement_business_number"),)


class SettlementItem(db.Model):
    __tablename__ = "settlement_items"
    id = db.Column(db.Integer, primary_key=True)
    settlement_id = db.Column(db.Integer, db.ForeignKey("courier_settlements.id"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    expected_amount = db.Column(db.Numeric(12, 2), nullable=False)
    collected_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    transferred_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    settlement = db.relationship("CourierSettlement", back_populates="items")
    order = db.relationship("Order")
    __table_args__ = (db.UniqueConstraint("settlement_id", "order_id", name="uq_settlement_order"),)


class ReturnRecord(db.Model):
    __tablename__ = "return_records"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    shipment_id = db.Column(db.Integer, db.ForeignKey("shipments.id"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    reason = db.Column(db.String(255), nullable=False)
    shipping_expense = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    product_condition = db.Column(db.String(32), nullable=False, default="unknown")
    refund_status = db.Column(db.String(32), nullable=False, default="not_requested")
    restock_status = db.Column(db.String(32), nullable=False, default="pending")
    physically_received = db.Column(db.Boolean, nullable=False, default=False)
    restock_approved = db.Column(db.Boolean, nullable=False, default=False)
    received_at = db.Column(db.DateTime)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    shipment = db.relationship("Shipment")
    order = db.relationship("Order")
    items = db.relationship("ReturnItem", back_populates="return_record", cascade="all, delete-orphan")


class ReturnItem(db.Model):
    __tablename__ = "return_items"
    id = db.Column(db.Integer, primary_key=True)
    return_record_id = db.Column(db.Integer, db.ForeignKey("return_records.id"), nullable=False, index=True)
    order_item_id = db.Column(db.Integer, db.ForeignKey("order_items.id"), nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False)
    refund_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0"))
    restocked_quantity = db.Column(db.Integer, nullable=False, default=0)
    return_record = db.relationship("ReturnRecord", back_populates="items")
    order_item = db.relationship("OrderItem")
    __table_args__ = (db.UniqueConstraint("return_record_id", "order_item_id", name="uq_return_record_order_item"),)


class Expense(db.Model):
    __tablename__ = "expenses"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    description = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(64), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    expense_date = db.Column(db.Date, nullable=False)
    payment_method = db.Column(db.String(64), nullable=False)
    supplier = db.Column(db.String(160))
    reference = db.Column(db.String(128))
    notes = db.Column(db.Text)
    document_path = db.Column(db.String(255))
    original_name = db.Column(db.String(255))
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class FinancialAuditLog(db.Model):
    __tablename__ = "financial_audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    entity_type = db.Column(db.String(64), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(32), nullable=False)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class Permission(db.Model):
    __tablename__ = "permissions"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(64), nullable=False, unique=True)
    description = db.Column(db.String(160), nullable=False)


class RolePermission(db.Model):
    __tablename__ = "role_permissions"
    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    permission_id = db.Column(db.Integer, db.ForeignKey("permissions.id"), nullable=False, index=True)
    __table_args__ = (
        db.UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
    )


class MembershipPermission(db.Model):
    __tablename__ = "membership_permissions"
    id = db.Column(db.Integer, primary_key=True)
    membership_id = db.Column(
        db.Integer, db.ForeignKey("business_memberships.id"), nullable=False, index=True
    )
    permission_id = db.Column(db.Integer, db.ForeignKey("permissions.id"), nullable=False, index=True)
    granted = db.Column(db.Boolean, nullable=False, default=False)
    permission = db.relationship("Permission")
    __table_args__ = (
        db.UniqueConstraint("membership_id", "permission_id", name="uq_membership_permission"),
    )


class LoginAttempt(db.Model):
    __tablename__ = "login_attempts"
    id = db.Column(db.Integer, primary_key=True)
    bucket_key = db.Column(db.String(64), nullable=False, index=True)
    attempted_at = db.Column(db.DateTime, nullable=False, index=True)


class SubscriptionPlan(db.Model):
    __tablename__ = "subscription_plans"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(40), nullable=False, unique=True)
    name = db.Column(db.String(80), nullable=False)
    monthly_price = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="ALL")
    features_json = db.Column(db.Text, nullable=False, default="[]")
    usage_limits_json = db.Column(db.Text, nullable=False, default="{}")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class BusinessSubscription(db.Model):
    __tablename__ = "business_subscriptions"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(
        db.Integer, db.ForeignKey("businesses.id"), nullable=False, unique=True, index=True
    )
    plan_id = db.Column(db.Integer, db.ForeignKey("subscription_plans.id"), nullable=False)
    status = db.Column(db.String(24), nullable=False, index=True)
    trial_started_at = db.Column(db.DateTime)
    trial_ends_at = db.Column(db.DateTime)
    current_period_start = db.Column(db.DateTime)
    current_period_end = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    business = db.relationship("Business", back_populates="subscription")
    plan = db.relationship("SubscriptionPlan")


class SubscriptionPayment(db.Model):
    __tablename__ = "subscription_payments"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("business_subscriptions.id"), nullable=False, index=True
    )
    plan_id = db.Column(db.Integer, db.ForeignKey("subscription_plans.id"), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="pending", index=True)
    reference = db.Column(db.String(120))
    note = db.Column(db.String(500))
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    confirmed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    confirmed_at = db.Column(db.DateTime)
    business = db.relationship("Business")
    plan = db.relationship("SubscriptionPlan")
    __table_args__ = (
        db.UniqueConstraint("business_id", "reference", name="uq_subscription_payment_reference"),
    )


class SubscriptionHistory(db.Model):
    __tablename__ = "subscription_history"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("business_subscriptions.id"), nullable=False, index=True
    )
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(40), nullable=False)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class TeamInvitation(db.Model):
    __tablename__ = "team_invitations"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    email = db.Column(db.String(255), nullable=False, index=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    invited_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    accepted_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    business = db.relationship("Business")
    role = db.relationship("Role")


class TeamAuditLog(db.Model):
    __tablename__ = "team_audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    subject_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(40), nullable=False)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class EmailVerificationToken(db.Model):
    __tablename__ = "email_verification_tokens"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    user = db.relationship("User")


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    user = db.relationship("User")


class PlatformAuditLog(db.Model):
    __tablename__ = "platform_audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    action = db.Column(db.String(64), nullable=False, index=True)
    object_type = db.Column(db.String(40), nullable=False)
    object_id = db.Column(db.String(64), nullable=False)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    actor = db.relationship("User")


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, index=True)
    severity = db.Column(db.String(16), nullable=False, default="info")
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.String(1000), nullable=False, default="")
    link_path = db.Column(db.String(255))
    required_permission = db.Column(db.String(64))
    dedupe_key = db.Column(db.String(160), nullable=False)
    read_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    __table_args__ = (
        db.UniqueConstraint("business_id", "user_id", "dedupe_key", name="uq_notifications_recipient_dedupe"),
        db.Index("ix_notifications_recipient_unread", "business_id", "user_id", "read_at"),
    )


class NotificationPreference(db.Model):
    __tablename__ = "notification_preferences"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False)
    in_app_enabled = db.Column(db.Boolean, nullable=False, default=True)
    email_enabled = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (
        db.UniqueConstraint("business_id", "user_id", "category", name="uq_notification_pref"),
    )


class EmailOutbox(db.Model):
    __tablename__ = "email_outbox"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    notification_id = db.Column(db.Integer, db.ForeignKey("notifications.id"), index=True)
    to_email = db.Column(db.String(255), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    text_body = db.Column(db.Text, nullable=False)
    html_body = db.Column(db.Text)
    status = db.Column(db.String(16), nullable=False, default="preview")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    sent_at = db.Column(db.DateTime)
    __table_args__ = (db.Index("ix_email_outbox_status_created", "status", "created_at"),)


class SupportTicket(db.Model):
    __tablename__ = "support_tickets"
    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    assigned_admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    subject = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(32), nullable=False, default="other")
    priority = db.Column(db.String(16), nullable=False, default="normal")
    status = db.Column(db.String(24), nullable=False, default="open")
    last_activity_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    closed_at = db.Column(db.DateTime)
    business = db.relationship("Business")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    assigned_admin = db.relationship("User", foreign_keys=[assigned_admin_id])
    messages = db.relationship(
        "SupportTicketMessage", back_populates="ticket", order_by="SupportTicketMessage.id",
        cascade="all, delete-orphan",
    )
    __table_args__ = (
        db.Index("ix_support_tickets_business_status", "business_id", "status"),
        db.Index("ix_support_tickets_status_activity", "status", "last_activity_at"),
    )


class SupportTicketMessage(db.Model):
    __tablename__ = "support_ticket_messages"
    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("support_tickets.id"), nullable=False, index=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    is_platform_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_internal = db.Column(db.Boolean, nullable=False, default=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    ticket = db.relationship("SupportTicket", back_populates="messages")
    author = db.relationship("User")


class LegalAcceptance(db.Model):
    """A user's acceptance of one version of a legal document (append-only)."""
    __tablename__ = "legal_acceptances"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    document = db.Column(db.String(32), nullable=False)
    version = db.Column(db.String(40), nullable=False)
    accepted_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    ip_hash = db.Column(db.String(64))
    user = db.relationship("User")
    __table_args__ = (
        db.UniqueConstraint("user_id", "document", "version", name="uq_legal_acceptance_version"),
    )


class DataRequest(db.Model):
    """Privacy request (access, deletion, account closure). Never deletes data by itself."""
    __tablename__ = "data_requests"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), index=True)
    request_type = db.Column(db.String(24), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="submitted", index=True)
    details = db.Column(db.String(2000), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    handled_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    handled_at = db.Column(db.DateTime)
    resolution_note = db.Column(db.String(2000))
    user = db.relationship("User", foreign_keys=[user_id])
    business = db.relationship("Business")
    handled_by = db.relationship("User", foreign_keys=[handled_by_id])
