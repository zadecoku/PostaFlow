import csv
import re
from decimal import Decimal
from io import BytesIO, StringIO

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import login_required
from openpyxl import Workbook
from sqlalchemy import or_

from ..extensions import db
from ..models import Customer, Order
from ..tenant import current_business, require_permission


customers_bp = Blueprint("customers", __name__, url_prefix="/customers")


def normalize_phone(value):
    return re.sub(r"\D", "", value or "")


def formula_safe(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _customer_duplicate(business_id, name, phone, email, exclude_id=None):
    normalized = normalize_phone(phone)
    query = Customer.query.filter_by(business_id=business_id)
    if exclude_id:
        query = query.filter(Customer.id != exclude_id)
    candidates = query.all()
    for customer in candidates:
        if normalized and normalize_phone(customer.phone) == normalized:
            return customer
        if normalized and normalize_phone(customer.alternate_phone or "") == normalized:
            return customer
        if email and customer.email and customer.email.strip().lower() == email.strip().lower():
            return customer
    return None


@customers_bp.route("/")
@login_required
def index():
    require_permission("view_customers")
    business = current_business()
    search = request.args.get("q", "").strip()
    city = request.args.get("city", "").strip()
    status = request.args.get("status", "active").strip()
    sort = request.args.get("sort", "name").strip()
    query = Customer.query.filter_by(business_id=business.id)
    if status == "active":
        query = query.filter_by(active=True)
    elif status == "archived":
        query = query.filter_by(active=False)
    if search:
        needle = f"%{search}%"
        query = query.filter(or_(
            Customer.name.ilike(needle),
            Customer.phone.ilike(needle),
            Customer.alternate_phone.ilike(needle),
            Customer.email.ilike(needle),
        ))
    if city:
        query = query.filter(Customer.city == city)
    if sort == "recent":
        query = query.order_by(Customer.created_at.desc())
    elif sort == "city":
        query = query.order_by(Customer.city, Customer.name)
    else:
        query = query.order_by(Customer.name)
    pagination = query.paginate(
        page=max(request.args.get("page", 1, type=int), 1),
        per_page=25,
        error_out=False,
    )
    cities = [row.city for row in db.session.query(Customer.city).filter_by(
        business_id=business.id
    ).distinct().order_by(Customer.city).all()]
    return render_template(
        "customers/index.html",
        customers=pagination.items,
        pagination=pagination,
        search=search,
        city=city,
        status=status,
        sort=sort,
        cities=cities,
    )


@customers_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_customers")
    business = current_business()
    if request.method == "POST":
        name = request.form["name"].strip()
        phone = request.form["phone"].strip()
        email = request.form.get("email", "").strip().lower() or None
        customer = Customer(
            business_id=business.id,
            name=name,
            phone=phone,
            phone_normalized=normalize_phone(phone),
            alternate_phone=request.form.get("alternate_phone", "").strip() or None,
            email=email,
            city=request.form["city"].strip(),
            address=request.form["address"].strip(),
            notes=request.form.get("notes", "").strip(),
            active=True,
        )
        duplicate = _customer_duplicate(business.id, name, phone, email)
        if not customer.name or not customer.phone or not customer.city or not customer.address:
            flash("Emri, telefoni, qyteti dhe adresa janë të detyrueshëm.", "error")
        elif duplicate:
            flash(f"Ka një klient të ngjashëm: {duplicate.name}. Kontrolloni të dhënat para ruajtjes.", "warning")
        else:
            db.session.add(customer)
            db.session.commit()
            flash("Klienti u shtua.", "success")
            return redirect(url_for("customers.detail", customer_id=customer.id))
    return render_template("customers/form.html", customer=None)


@customers_bp.route("/<int:customer_id>")
@login_required
def detail(customer_id):
    require_permission("view_customers")
    business = current_business()
    customer = db.session.get(Customer, customer_id)
    if not customer or customer.business_id != business.id:
        abort(404)
    orders = Order.query.filter_by(
        business_id=business.id,
        customer_id=customer.id,
    ).order_by(Order.created_at.desc()).all()
    completed = [order for order in orders if order.status == "delivered"]
    cancelled = [order for order in orders if order.status == "cancelled"]
    returned = [order for order in orders if order.status == "returned"]
    completed_value = sum(
        (
            item.unit_price_snapshot * item.quantity
            for order in completed
            for item in order.items
        ),
        Decimal("0"),
    )
    average = completed_value / len(completed) if completed else Decimal("0")
    last_purchase = completed[0].created_at if completed else None
    return render_template(
        "customers/detail.html",
        customer=customer,
        orders=orders,
        completed_count=len(completed),
        cancelled_count=len(cancelled),
        returned_count=len(returned),
        completed_value=completed_value,
        average_value=average,
        last_purchase=last_purchase,
    )


@customers_bp.route("/<int:customer_id>/edit", methods=["GET", "POST"])
@login_required
def edit(customer_id):
    require_permission("manage_customers")
    business = current_business()
    customer = db.session.get(Customer, customer_id)
    if not customer or customer.business_id != business.id:
        abort(404)
    if request.method == "POST":
        name = request.form["name"].strip()
        phone = request.form["phone"].strip()
        email = request.form.get("email", "").strip().lower() or None
        duplicate = _customer_duplicate(business.id, name, phone, email, exclude_id=customer.id)
        if duplicate:
            flash(f"Ka një klient tjetër të ngjashëm: {duplicate.name}.", "warning")
            return render_template("customers/form.html", customer=customer)
        customer.name = name
        customer.phone = phone
        customer.phone_normalized = normalize_phone(phone)
        customer.alternate_phone = request.form.get("alternate_phone", "").strip() or None
        customer.email = email
        customer.city = request.form["city"].strip()
        customer.address = request.form["address"].strip()
        customer.notes = request.form.get("notes", "").strip()
        db.session.commit()
        flash("Klienti u përditësua.", "success")
        return redirect(url_for("customers.detail", customer_id=customer.id))
    return render_template("customers/form.html", customer=customer)


@customers_bp.route("/<int:customer_id>/archive", methods=["POST"])
@login_required
def archive(customer_id):
    require_permission("manage_customers")
    business = current_business()
    customer = db.session.get(Customer, customer_id)
    if not customer or customer.business_id != business.id:
        abort(404)
    customer.active = False
    db.session.commit()
    flash("Klienti u arkivua.", "success")
    return redirect(url_for("customers.index"))


@customers_bp.route("/<int:customer_id>/restore", methods=["POST"])
@login_required
def restore(customer_id):
    require_permission("manage_customers")
    business = current_business()
    customer = db.session.get(Customer, customer_id)
    if not customer or customer.business_id != business.id:
        abort(404)
    customer.active = True
    db.session.commit()
    flash("Klienti u rikthye.", "success")
    return redirect(url_for("customers.detail", customer_id=customer.id))


def _authorized_customers():
    business = current_business()
    return Customer.query.filter_by(business_id=business.id).order_by(Customer.name).all()


@customers_bp.route("/export.csv")
@login_required
def export_csv():
    require_permission("export_business_data")
    customers = _authorized_customers()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Emri", "Telefoni", "Telefoni alternativ", "Email", "Qyteti", "Adresa", "Statusi"])
    for customer in customers:
        writer.writerow([
            formula_safe(customer.name), formula_safe(customer.phone),
            formula_safe(customer.alternate_phone), formula_safe(customer.email),
            formula_safe(customer.city), formula_safe(customer.address),
            "Aktiv" if customer.active else "Arkivuar",
        ])
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=klientet.csv"
    return response


@customers_bp.route("/export.xlsx")
@login_required
def export_xlsx():
    require_permission("export_business_data")
    customers = _authorized_customers()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Klientët"
    sheet.append(["Emri", "Telefoni", "Telefoni alternativ", "Email", "Qyteti", "Adresa", "Statusi"])
    for customer in customers:
        sheet.append([
            formula_safe(customer.name), formula_safe(customer.phone),
            formula_safe(customer.alternate_phone), formula_safe(customer.email),
            formula_safe(customer.city), formula_safe(customer.address),
            "Aktiv" if customer.active else "Arkivuar",
        ])
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(
        stream,
        as_attachment=True,
        download_name="klientet.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
