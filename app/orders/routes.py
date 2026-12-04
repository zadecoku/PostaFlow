from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from io import BytesIO, StringIO
import csv
import json
import secrets
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response, send_file
from flask_login import login_required, current_user
from sqlalchemy import or_
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from ..extensions import db
from ..models import (
    Order, OrderItem, Customer, Product, ProductVariant, InventoryMovement,
    BusinessSubscription, OrderActivity, Shipment, ReturnRecord, Courier,
)
from ..tenant import current_business, require_permission
from ..subscriptions.service import enforce_quota
from ..inventory_service import reserve, release, fulfill, adjust

orders_bp = Blueprint("orders", __name__, url_prefix="/orders")

ORDER_SOURCES = (
    "Instagram", "Facebook", "WhatsApp", "TikTok", "Website",
    "Telefon", "Dyqan fizik", "Tjetër",
)
PAYMENT_METHODS = ("not_specified", "cash", "bank", "card", "cod")


def normalize_source(value):
    value = (value or "").strip()
    if not value:
        return "Tjetër"
    aliases = {
        "instagram": "Instagram",
        "facebook": "Facebook",
        "whatsapp": "WhatsApp",
        "tiktok": "TikTok",
        "website": "Website",
        "faqja e internetit": "Website",
        "telefon": "Telefon",
        "telephone": "Telefon",
        "physical store": "Dyqan fizik",
        "dyqan fizik": "Dyqan fizik",
        "other": "Tjetër",
    }
    return aliases.get(value.lower(), value[:40])


def record_activity(order, event_type, previous=None, new=None, reason=None, user_id=None):
    db.session.add(OrderActivity(
        business_id=order.business_id,
        order_id=order.id,
        event_type=event_type,
        previous_value=str(previous) if previous is not None else None,
        new_value=str(new) if new is not None else None,
        user_id=user_id or current_user.id,
        reason=reason,
    ))


def new_order_number(business_id):
    base = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    for _ in range(20):
        candidate = f"PF-{base}-{secrets.token_hex(3).upper()}"
        if not Order.query.filter_by(
            business_id=business_id,
            order_number=candidate,
        ).first():
            return candidate
    candidate = f"PF-{base}-{secrets.token_hex(8).upper()}"
    return candidate

VALID_TRANSITIONS = {
    "new": {"confirmed", "cancelled"},
    "confirmed": {"preparing", "cancelled"},
    "preparing": {"ready", "cancelled"},
    "ready": {"shipped", "cancelled"},
    "shipped": {"delivered", "returned"},
    "delivered": {"returned"},
    "returned": set(),
    "cancelled": set(),
}


@orders_bp.route("/")
@login_required
def index():
    require_permission("view_orders")
    business = current_business()
    status = request.args.get("status", "").strip()
    payment_status = request.args.get("payment_status", "").strip()
    source = request.args.get("source", "").strip()
    city = request.args.get("city", "").strip()
    employee_id = request.args.get("employee", type=int)
    q = request.args.get("q", "").strip()
    archived = request.args.get("archived", "active").strip()
    sort = request.args.get("sort", "newest").strip()
    start = request.args.get("start", "").strip()
    end = request.args.get("end", "").strip()
    min_total = request.args.get("min_total", "").strip()
    max_total = request.args.get("max_total", "").strip()

    query = Order.query.filter_by(business_id=business.id)
    query = query.filter(Order.archived.is_(archived == "archived")) if archived != "all" else query
    if status:
        query = query.filter_by(status=status)
    if payment_status:
        query = query.filter_by(payment_status=payment_status)
    if source:
        query = query.filter_by(source=source)
    if employee_id:
        query = query.filter_by(responsible_user_id=employee_id)
    if city:
        query = query.join(Customer).filter(Customer.city == city)
    if q:
        query = query.join(Customer).filter(or_(
            Order.order_number.ilike(f"%{q}%"),
            Customer.name.ilike(f"%{q}%"),
            Customer.phone.ilike(f"%{q}%"),
            Customer.email.ilike(f"%{q}%"),
            Customer.address.ilike(f"%{q}%"),
        ))
    if start:
        try:
            query = query.filter(Order.created_at >= datetime.strptime(start, "%Y-%m-%d"))
        except ValueError:
            abort(400)
    if end:
        try:
            query = query.filter(Order.created_at < datetime.strptime(end, "%Y-%m-%d").replace(hour=23, minute=59, second=59))
        except ValueError:
            abort(400)
    if min_total:
        try:
            query = query.filter(Order.total >= Decimal(min_total))
        except InvalidOperation:
            abort(400)
    if max_total:
        try:
            query = query.filter(Order.total <= Decimal(max_total))
        except InvalidOperation:
            abort(400)
    if sort == "oldest":
        query = query.order_by(Order.created_at.asc())
    elif sort == "total_desc":
        query = query.order_by(Order.total.desc())
    elif sort == "total_asc":
        query = query.order_by(Order.total.asc())
    else:
        query = query.order_by(Order.created_at.desc())
    pagination = query.paginate(
        page=max(request.args.get("page", 1, type=int), 1),
        per_page=25,
        error_out=False,
    )
    cities = [row.city for row in db.session.query(Customer.city).filter_by(
        business_id=business.id
    ).distinct().order_by(Customer.city).all()]
    return render_template(
        "orders/index.html",
        orders=pagination.items,
        pagination=pagination,
        status=status,
        payment_status=payment_status,
        source=source,
        city=city,
        employee_id=employee_id,
        q=q,
        archived=archived,
        sort=sort,
        start=start,
        end=end,
        min_total=min_total,
        max_total=max_total,
        cities=cities,
        sources=ORDER_SOURCES,
    )


@orders_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("create_orders")
    business = current_business()
    customers = Customer.query.filter_by(business_id=business.id).order_by(Customer.name).all()
    products = Product.query.filter_by(business_id=business.id, active=True).order_by(Product.name).all()
    variants = ProductVariant.query.filter_by(
        business_id=business.id,
        active=True,
    ).all()
    variants_by_product = {
        product.id: [
            variant for variant in variants
            if variant.product_id == product.id and variant.active
        ]
        for product in products
    }
    if request.method == "POST":
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
        enforce_quota(subscription, business.id, "order")
        customer_id = int(request.form["customer_id"])
        product_ids = request.form.getlist("product_id")
        variant_ids = request.form.getlist("variant_id")
        quantities = request.form.getlist("quantity")
        customer = db.session.get(Customer, customer_id)
        if not customer or customer.business_id != business.id:
            abort(403)
        if not product_ids:
            flash("Shtoni të paktën një produkt.", "error")
            return render_template(
                "orders/form.html",
                customers=customers,
                products=products,
                variants=variants,
                variants_by_product=variants_by_product,
                sources=ORDER_SOURCES,
                payment_methods=PAYMENT_METHODS,
            )
        try:
            shipping_fee = Decimal(request.form.get("shipping_fee", "0"))
            discount = Decimal(request.form.get("discount", "0"))
        except InvalidOperation:
            flash("Pagesa e transportit dhe zbritja nuk janë të vlefshme.", "error")
            return render_template("orders/form.html", customers=customers, products=products, variants=variants, variants_by_product=variants_by_product, sources=ORDER_SOURCES, payment_methods=PAYMENT_METHODS)
        if shipping_fee < 0 or discount < 0:
            flash("Vlerat monetare nuk mund të jenë negative.", "error")
            return render_template("orders/form.html", customers=customers, products=products, variants=variants, variants_by_product=variants_by_product, sources=ORDER_SOURCES, payment_methods=PAYMENT_METHODS)
        order = Order(
            business_id=business.id,
            customer_id=customer.id,
            order_number=new_order_number(business.id),
            status="new",
            source=normalize_source(request.form.get("source", "Website")),
            payment_status="pending",
            payment_method=request.form.get("payment_method", "not_specified"),
            shipping_fee=shipping_fee,
            discount=discount,
            delivery_address=request.form.get("delivery_address", "").strip() or customer.address,
            contact_phone=request.form.get("contact_phone", "").strip() or customer.phone,
            contact_email=request.form.get("contact_email", "").strip() or customer.email,
            notes=request.form.get("notes", "").strip(),
            customer_notes=request.form.get("customer_notes", "").strip(),
            responsible_user_id=current_user.id,
        )
        db.session.add(order)
        db.session.flush()
        record_activity(order, "created", new=order.status)
        total = shipping_fee - discount
        try:
            for product_id, variant_id, quantity_text in zip(product_ids, variant_ids or [""] * len(product_ids), quantities):
                product = db.session.get(Product, int(product_id))
                quantity = int(quantity_text)
                if quantity == 0:
                    continue
                if not product or product.business_id != business.id:
                    abort(403)
                if quantity <= 0:
                    raise ValueError("quantity")
                variant = None
                if variant_id:
                    variant = db.session.get(ProductVariant, int(variant_id))
                    if not variant or variant.business_id != business.id or variant.product_id != product.id:
                        abort(403)
                    if not variant.active:
                        raise ValueError("stock")
                    available = variant.physical_stock - variant.reserved_stock
                    selling_price = variant.selling_price
                    purchase_cost = variant.purchase_cost
                    sku = variant.sku or product.sku
                    variant_attributes = variant.attributes_json
                else:
                    if product.variants and any(item.active for item in product.variants):
                        raise ValueError("variant_required")
                    available = product.stock_quantity - product.reserved_quantity
                    selling_price = product.selling_price
                    purchase_cost = product.purchase_cost
                    sku = product.sku
                    variant_attributes = None
                if available < quantity:
                    raise ValueError("stock")
                reserve(
                    business.id, product.id, quantity, current_user.id,
                    "order", order.id,
                    variant_id=variant.id if variant else None,
                )
                item = OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    variant_id=variant.id if variant else None,
                    quantity=quantity,
                    unit_price_snapshot=selling_price,
                    unit_cost_snapshot=purchase_cost,
                    product_name_snapshot=product.name,
                    sku_snapshot=sku,
                    variant_attributes_snapshot=variant_attributes,
                )
                db.session.add(item)
                total += selling_price * quantity
        except ValueError as exc:
            db.session.rollback()
            flash("Sasia nuk është e vlefshme ose stoku nuk mjafton.", "error")
            return render_template("orders/form.html", customers=customers, products=products, variants=variants, variants_by_product=variants_by_product, sources=ORDER_SOURCES, payment_methods=PAYMENT_METHODS)
        order.total = total
        db.session.commit()
        flash("Porosia u krijua.", "success")
        return redirect(url_for("orders.index"))
    return render_template("orders/form.html", customers=customers, products=products, variants=variants, variants_by_product=variants_by_product, sources=ORDER_SOURCES, payment_methods=PAYMENT_METHODS)


@orders_bp.route("/<int:order_id>")
@login_required
def detail(order_id):
    require_permission("view_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    shipment = Shipment.query.filter_by(business_id=business.id, order_id=order.id).first()
    returns = ReturnRecord.query.filter_by(business_id=business.id, order_id=order.id).all()
    activities = OrderActivity.query.filter_by(
        business_id=business.id,
        order_id=order.id,
    ).order_by(OrderActivity.created_at.asc()).all()
    subtotal = sum(
        (item.unit_price_snapshot * item.quantity for item in order.items),
        Decimal("0"),
    )
    return render_template(
        "orders/detail.html",
        order=order,
        shipment=shipment,
        returns=returns,
        activities=activities,
        subtotal=subtotal,
    )


@orders_bp.route("/<int:order_id>/edit", methods=["GET", "POST"])
@login_required
def edit(order_id):
    require_permission("edit_orders")
    business = current_business()
    order = db.session.query(Order).filter(
        Order.id == order_id,
        Order.business_id == business.id,
    ).with_for_update().first()
    if not order:
        abort(404)
    if order.status not in {"new", "confirmed", "preparing", "ready"}:
        flash("Porositë e përmbushura, të anuluara ose të kthyera nuk mund të redaktohen.", "error")
        return redirect(url_for("orders.detail", order_id=order.id))
    if Shipment.query.filter_by(business_id=business.id, order_id=order.id).first():
        flash("Porosia nuk mund të redaktohet pasi ka një dërgesë.", "error")
        return redirect(url_for("orders.detail", order_id=order.id))

    customers = Customer.query.filter_by(business_id=business.id, active=True).order_by(Customer.name).all()
    products = Product.query.filter_by(business_id=business.id, active=True).order_by(Product.name).all()
    variants = ProductVariant.query.filter_by(business_id=business.id, active=True).all()
    variants_by_product = {
        product.id: [variant for variant in variants if variant.product_id == product.id and variant.active]
        for product in products
    }
    if request.method == "POST":
        submitted_version = request.form.get("edit_version", type=int)
        if submitted_version != order.edit_version:
            flash("Porosia u ndryshua nga një përdorues tjetër. Rifreskojeni dhe provoni përsëri.", "error")
            return redirect(url_for("orders.edit", order_id=order.id))
        customer = db.session.get(Customer, request.form.get("customer_id", type=int))
        if not customer or customer.business_id != business.id:
            abort(403)
        try:
            shipping_fee = Decimal(request.form.get("shipping_fee", "0"))
            discount = Decimal(request.form.get("discount", "0"))
        except InvalidOperation:
            flash("Transporti ose zbritja nuk është e vlefshme.", "error")
            return redirect(url_for("orders.edit", order_id=order.id))
        if shipping_fee < 0 or discount < 0:
            flash("Transporti dhe zbritja nuk mund të jenë negative.", "error")
            return redirect(url_for("orders.edit", order_id=order.id))

        product_ids = request.form.getlist("product_id")
        variant_ids = request.form.getlist("variant_id")
        quantities = request.form.getlist("quantity")
        old_items = list(order.items)
        try:
            for item in old_items:
                release(
                    business.id, item.product_id, item.quantity, current_user.id,
                    "order", order.id, variant_id=item.variant_id,
                    reason="Lirim rezervimi për ndryshim porosie",
                )
            for item in old_items:
                db.session.delete(item)
            db.session.flush()

            total = shipping_fee - discount
            for product_id, variant_id, quantity_text in zip(product_ids, variant_ids or [""] * len(product_ids), quantities):
                if not product_id:
                    continue
                product = db.session.get(Product, int(product_id))
                quantity = int(quantity_text)
                if quantity <= 0:
                    continue
                if not product or product.business_id != business.id:
                    abort(403)
                variant = None
                if variant_id:
                    variant = db.session.get(ProductVariant, int(variant_id))
                    if not variant or variant.business_id != business.id or variant.product_id != product.id or not variant.active:
                        raise ValueError("variant")
                    available = variant.physical_stock - variant.reserved_stock
                    selling_price = variant.selling_price
                    purchase_cost = variant.purchase_cost
                    sku = variant.sku or product.sku
                    variant_attributes = variant.attributes_json
                else:
                    if product.variants and any(item.active for item in product.variants):
                        raise ValueError("variant")
                    available = product.stock_quantity - product.reserved_quantity
                    selling_price = product.selling_price
                    purchase_cost = product.purchase_cost
                    sku = product.sku
                    variant_attributes = None
                if available < quantity:
                    raise ValueError("stock")
                current_reserved = (
                    variant.reserved_stock if variant else product.reserved_quantity
                )
                reserved_delta = quantity - current_reserved
                adjust(
                    business.id, product.id, 0, reserved_delta, current_user.id,
                    f"order_reservation_edit_{order.edit_version}",
                    "Rezervim i ri për ndryshim porosie",
                    variant_id=variant.id if variant else None,
                    reference_type="order",
                    reference_id=order.id,
                )
                db.session.add(OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    variant_id=variant.id if variant else None,
                    quantity=quantity,
                    unit_price_snapshot=selling_price,
                    unit_cost_snapshot=purchase_cost,
                    product_name_snapshot=product.name,
                    sku_snapshot=sku,
                    variant_attributes_snapshot=variant_attributes,
                ))
                total += selling_price * quantity
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash("Redaktimi u anulua sepse produkti, varianti ose stoku nuk është i vlefshëm.", "error")
            return redirect(url_for("orders.edit", order_id=order_id))

        order.customer_id = customer.id
        order.delivery_address = request.form.get("delivery_address", "").strip() or customer.address
        order.contact_phone = request.form.get("contact_phone", "").strip() or customer.phone
        order.contact_email = request.form.get("contact_email", "").strip() or customer.email
        order.source = normalize_source(request.form.get("source", order.source))
        order.shipping_fee = shipping_fee
        order.discount = discount
        order.total = total
        order.notes = request.form.get("notes", "").strip()
        order.customer_notes = request.form.get("customer_notes", "").strip()
        order.payment_method = request.form.get("payment_method", order.payment_method)
        order.edit_version += 1
        record_activity(order, "order_edited", previous=None, new=order.edit_version)
        db.session.commit()
        flash("Porosia u përditësua dhe rezervimet u rillogaritën.", "success")
        return redirect(url_for("orders.detail", order_id=order.id))
    return render_template(
        "orders/edit.html",
        order=order,
        customers=customers,
        products=products,
        variants=variants,
        variants_by_product=variants_by_product,
        sources=ORDER_SOURCES,
        payment_methods=PAYMENT_METHODS,
    )


@orders_bp.route("/<int:order_id>/duplicate", methods=["POST"])
@login_required
def duplicate(order_id):
    require_permission("create_orders")
    business = current_business()
    source_order = db.session.get(Order, order_id)
    if not source_order or source_order.business_id != business.id:
        abort(404)
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    enforce_quota(subscription, business.id, "order")
    new_order = Order(
        business_id=business.id,
        customer_id=source_order.customer_id,
        order_number=new_order_number(business.id),
        status="new",
        source=normalize_source(source_order.source),
        payment_status="pending",
        payment_method="not_specified",
        shipping_fee=source_order.shipping_fee,
        discount=source_order.discount,
        delivery_address=source_order.delivery_address,
        contact_phone=source_order.contact_phone,
        contact_email=source_order.contact_email,
        notes=source_order.notes,
        customer_notes=source_order.customer_notes,
        responsible_user_id=current_user.id,
    )
    db.session.add(new_order)
    db.session.flush()
    record_activity(new_order, "duplicated", previous=source_order.order_number, new=new_order.order_number)
    total = source_order.shipping_fee - source_order.discount
    try:
        for old_item in source_order.items:
            product = db.session.get(Product, old_item.product_id)
            if not product or product.business_id != business.id or not product.active:
                raise ValueError("product")
            variant = db.session.get(ProductVariant, old_item.variant_id) if old_item.variant_id else None
            if variant:
                if not variant.active or variant.business_id != business.id or variant.product_id != product.id:
                    raise ValueError("variant")
                available = variant.physical_stock - variant.reserved_stock
                selling_price = variant.selling_price
                purchase_cost = variant.purchase_cost
                sku = variant.sku or product.sku
                variant_attributes = variant.attributes_json
            else:
                if product.variants and any(item.active for item in product.variants):
                    raise ValueError("variant")
                available = product.stock_quantity - product.reserved_quantity
                selling_price = product.selling_price
                purchase_cost = product.purchase_cost
                sku = product.sku
                variant_attributes = None
            if available < old_item.quantity:
                raise ValueError("stock")
            reserve(
                business.id, product.id, old_item.quantity, current_user.id,
                "order", new_order.id, variant_id=variant.id if variant else None,
                reason="Rezervim për porosi të dyfishuar",
            )
            db.session.add(OrderItem(
                order_id=new_order.id,
                product_id=product.id,
                variant_id=variant.id if variant else None,
                quantity=old_item.quantity,
                unit_price_snapshot=selling_price,
                unit_cost_snapshot=purchase_cost,
                product_name_snapshot=product.name,
                sku_snapshot=sku,
                variant_attributes_snapshot=variant_attributes,
            ))
            total += selling_price * old_item.quantity
    except ValueError:
        db.session.rollback()
        flash("Porosia nuk u dyfishua sepse një produkt, variant ose stok nuk është më i disponueshëm.", "error")
        return redirect(url_for("orders.detail", order_id=source_order.id))
    new_order.total = total
    db.session.commit()
    flash("Porosia u dyfishua dhe përdor çmimet aktuale.", "success")
    return redirect(url_for("orders.detail", order_id=new_order.id))


@orders_bp.route("/<int:order_id>/archive", methods=["POST"])
@login_required
def archive(order_id):
    require_permission("edit_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    order.archived = True
    record_activity(order, "archived", previous=False, new=True)
    db.session.commit()
    flash("Porosia u arkivua.", "success")
    return redirect(url_for("orders.index"))


@orders_bp.route("/<int:order_id>/print")
@login_required
def print_html(order_id):
    require_permission("view_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    return render_template("orders/print.html", order=order, packing=False)


@orders_bp.route("/<int:order_id>/packing")
@login_required
def packing_slip(order_id):
    require_permission("view_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    return render_template("orders/print.html", order=order, packing=True)


@orders_bp.route("/<int:order_id>/print.pdf")
@login_required
def print_pdf(order_id):
    require_permission("view_orders", "export_business_data")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, rightMargin=32, leftMargin=32, topMargin=38, bottomMargin=38)
    styles = getSampleStyleSheet()
    font_name = "Helvetica"
    try:
        pdfmetrics.registerFont(TTFont("AlbanianSans", r"C:\Windows\Fonts\arial.ttf"))
        font_name = "AlbanianSans"
    except Exception:
        pass
    for name in ("Title", "Heading1", "Heading2", "Normal"):
        styles[name].fontName = font_name
    story = [
        Paragraph("PostaFlow", styles["Title"]),
        Paragraph(business.name, styles["Heading2"]),
        Paragraph(f"Porosia {order.order_number}", styles["Heading1"]),
        Paragraph(f"Data: {order.created_at.strftime('%d/%m/%Y %H:%M')}", styles["Normal"]),
        Paragraph(f"Klienti: {order.customer.name}", styles["Normal"]),
        Paragraph(f"Adresa: {order.delivery_address or order.customer.address}", styles["Normal"]),
        Paragraph(f"Telefoni: {order.contact_phone or order.customer.phone}", styles["Normal"]),
        Spacer(1, 12),
    ]
    table_rows = [["Produkti", "Varianti", "SKU", "Sasia", "Çmimi", "Nëntotali"]]
    for item in order.items:
        table_rows.append([
            item.product_name_snapshot or item.product.name,
            item.variant_attributes_snapshot or "—",
            item.sku_snapshot or item.product.sku,
            str(item.quantity),
            str(item.unit_price_snapshot),
            str(item.unit_price_snapshot * item.quantity),
        ])
    table = Table(table_rows, repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4F46E5")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]))
    story.append(table)
    story.append(Spacer(1, 12))
    story.append(Paragraph(f"Zbritja: {order.discount} {business.currency}", styles["Normal"]))
    story.append(Paragraph(f"Transporti: {order.shipping_fee} {business.currency}", styles["Normal"]))
    story.append(Paragraph(f"Totali: {order.total} {business.currency}", styles["Normal"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Ky dokument është përmbledhje operative, jo faturë fiskale.", styles["Normal"]))
    doc.build(story)
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name=f"{order.order_number}.pdf", mimetype="application/pdf")


@orders_bp.route("/<int:order_id>/restore", methods=["POST"])
@login_required
def restore(order_id):
    require_permission("edit_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    order.archived = False
    record_activity(order, "restored", previous=True, new=False)
    db.session.commit()
    flash("Porosia u rikthye.", "success")
    return redirect(url_for("orders.detail", order_id=order.id))


@orders_bp.route("/bulk", methods=["POST"])
@login_required
def bulk():
    require_permission("edit_orders")
    business = current_business()
    action = request.form.get("action", "")
    ids = request.form.getlist("order_id")
    success = 0
    rejected = []
    if not ids:
        flash("Zgjidhni të paktën një porosi.", "error")
        return redirect(url_for("orders.index"))
    for raw_id in ids:
        try:
            order_id = int(raw_id)
        except (TypeError, ValueError):
            rejected.append("ID e pavlefshme")
            continue
        order = db.session.get(Order, order_id)
        if not order or order.business_id != business.id:
            rejected.append(str(order_id))
            continue
        if action == "archive":
            order.archived = True
            record_activity(order, "archived", previous=False, new=True)
            success += 1
        elif action == "restore":
            order.archived = False
            record_activity(order, "restored", previous=True, new=False)
            success += 1
        elif action == "status":
            new_status = request.form.get("status", "")
            if new_status not in VALID_TRANSITIONS.get(order.status, set()):
                rejected.append(f"{order.order_number}: kalim statusi i palejuar")
                continue
            previous_status = order.status
            if new_status == "cancelled" and order.status in {"new", "confirmed", "preparing", "ready"}:
                for item in order.items:
                    release(
                        business.id, item.product_id, item.quantity, current_user.id,
                        "order", order.id, variant_id=item.variant_id,
                    )
            if new_status == "shipped":
                for item in order.items:
                    fulfill(
                        business.id, item.product_id, item.quantity, current_user.id,
                        "order", order.id, variant_id=item.variant_id,
                    )
            order.status = new_status
            record_activity(order, "status_changed", previous_status, new_status)
            success += 1
        else:
            rejected.append(f"{order.order_number}: veprim i pavlefshëm")
    db.session.commit()
    if rejected:
        flash(f"{success} të suksesshme, {len(rejected)} të refuzuara: {'; '.join(rejected[:5])}", "warning")
    else:
        flash(f"{success} porosi u përditësuan.", "success")
    return redirect(url_for("orders.index"))


@orders_bp.route("/bulk/export.csv")
@login_required
def bulk_export_csv():
    require_permission("view_orders", "export_business_data")
    business = current_business()
    ids = request.args.getlist("order_id")
    query = Order.query.filter(
        Order.business_id == business.id,
        Order.id.in_([int(value) for value in ids if value.isdigit()]),
    ).order_by(Order.created_at.desc())
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Referenca", "Klienti", "Data", "Burimi", "Statusi", "Pagesa", "Totali", "Valuta"])
    for order in query.all():
        writer.writerow([
            order.order_number,
            order.customer.name,
            order.created_at.strftime("%Y-%m-%d %H:%M"),
            normalize_source(order.source),
            order.status,
            order.payment_status,
            str(order.total),
            business.currency,
        ])
    return Response(output.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=porosite.csv",
    })


@orders_bp.route("/<int:order_id>/status", methods=["POST"])
@login_required
def update_status(order_id):
    require_permission("edit_orders")
    business = current_business()
    order = db.session.get(Order, order_id)
    if not order or order.business_id != business.id:
        abort(404)
    new_status = request.form.get("status")
    if new_status not in VALID_TRANSITIONS.get(order.status, set()):
        flash("Kalimi i statusit nuk është i autorizuar.", "error")
        return redirect(url_for("orders.index"))
    previous_status = order.status
    if new_status == "cancelled" and order.status in {"new", "confirmed", "preparing", "ready"}:
        for item in order.items:
            release(
                business.id, item.product_id, item.quantity, current_user.id,
                "order", order.id,
                variant_id=item.variant_id,
            )
    if new_status == "shipped":
        for item in order.items:
            fulfill(
                business.id, item.product_id, item.quantity, current_user.id,
                "order", order.id,
                variant_id=item.variant_id,
            )
    if new_status == "returned":
        for item in order.items:
            adjust(
                business.id, item.product_id, item.quantity, 0, current_user.id,
                "resellable_product_return", f"Kthim i produktit të shitshëm për {order.order_number}",
                reference_type="order", reference_id=order.id,
                variant_id=item.variant_id,
            )
    order.status = new_status
    if new_status == "delivered":
        order.payment_status = "collected"
    record_activity(order, "status_changed", previous_status, new_status)
    db.session.commit()
    flash("Statusi i porosisë u përditësua.", "success")
    return redirect(url_for("orders.index"))
