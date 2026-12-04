from decimal import Decimal, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required
from sqlalchemy import or_, func
from ..extensions import db
from ..models import BusinessSettings, Courier, CourierTariff, Shipment, ReturnRecord
from ..tenant import current_business, require_permission

couriers_bp = Blueprint("couriers", __name__, url_prefix="/couriers")


def valid_money(value, default="0"):
    try:
        amount = Decimal(request.form.get(value, default).strip())
        if amount < 0:
            raise InvalidOperation
        return amount
    except (InvalidOperation, AttributeError):
        raise ValueError


@couriers_bp.route("/")
@login_required
def index():
    require_permission("view_couriers")
    business = current_business()
    search = request.args.get("q", "").strip()
    query = Courier.query.filter_by(business_id=business.id)
    if search:
        query = query.filter(or_(Courier.name.ilike(f"%{search}%"), Courier.phone.ilike(f"%{search}%")))
    page = max(request.args.get("page", 1, type=int), 1)
    couriers = query.order_by(Courier.active.desc(), Courier.name).paginate(page=page, per_page=20, error_out=False)
    return render_template("couriers/index.html", couriers=couriers, search=search)


@couriers_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_couriers")
    business = current_business()
    if request.method == "POST":
        try:
            delivery = valid_money("delivery_fee")
            returns = valid_money("return_fee")
            commission = valid_money("commission_percent")
        except ValueError:
            flash("Tarifat dhe komisioni duhet të jenë vlera monetare të vlefshme.", "error")
            return render_template("couriers/form.html")
        if commission > 100:
            flash("Komisioni nuk mund të kalojë 100%.", "error")
            return render_template("couriers/form.html")
        courier = Courier(
            business_id=business.id,
            name=request.form.get("name", "").strip(),
            contact_name=request.form.get("contact_name", "").strip(),
            phone=request.form.get("phone", "").strip(),
            email=request.form.get("email", "").strip(),
            address=request.form.get("address", "").strip(),
            default_delivery_fee=delivery,
            default_return_fee=returns,
            commission_percent=commission,
        )
        if not courier.name:
            flash("Emri i korrierit është i detyrueshëm.", "error")
            return render_template("couriers/form.html")
        db.session.add(courier)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Ekziston një korrier me këtë emër.", "error")
            return render_template("couriers/form.html")
        flash("Korrieri u shtua.", "success")
        return redirect(url_for("couriers.index"))
    return render_template("couriers/form.html")


@couriers_bp.route("/<int:courier_id>/edit", methods=["GET", "POST"])
@login_required
def edit(courier_id):
    require_permission("manage_couriers")
    business = current_business()
    courier = db.session.get(Courier, courier_id)
    if not courier or courier.business_id != business.id:
        abort(404)
    if request.method == "POST":
        try:
            delivery = valid_money("delivery_fee")
            returns = valid_money("return_fee")
            commission = valid_money("commission_percent")
        except ValueError:
            flash("Tarifat dhe komisioni duhet të jenë vlera monetare të vlefshme.", "error")
            return render_template("couriers/form.html", courier=courier)
        if commission > 100:
            flash("Komisioni nuk mund të kalojë 100%.", "error")
            return render_template("couriers/form.html", courier=courier)
        name = request.form.get("name", "").strip()
        if not name:
            flash("Emri i korrierit është i detyrueshëm.", "error")
            return render_template("couriers/form.html", courier=courier)
        courier.name = name
        courier.contact_name = request.form.get("contact_name", "").strip()
        courier.phone = request.form.get("phone", "").strip()
        courier.email = request.form.get("email", "").strip()
        courier.address = request.form.get("address", "").strip()
        courier.default_delivery_fee = delivery
        courier.default_return_fee = returns
        courier.commission_percent = commission
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Ekziston një korrier me këtë emër.", "error")
            return render_template("couriers/form.html", courier=courier)
        flash("Korrieri u përditësua.", "success")
        return redirect(url_for("couriers.index"))
    tariffs = CourierTariff.query.filter_by(business_id=business.id, courier_id=courier.id).all()
    return render_template("couriers/form.html", courier=courier, tariffs=tariffs)


@couriers_bp.route("/<int:courier_id>/archive", methods=["POST"])
@login_required
def archive(courier_id):
    require_permission("manage_couriers")
    business = current_business()
    courier = db.session.get(Courier, courier_id)
    if not courier or courier.business_id != business.id:
        abort(404)
    courier.active = False
    settings = BusinessSettings.query.filter_by(
        business_id=business.id,
        default_courier_id=courier.id,
    ).first()
    if settings:
        settings.default_courier_id = None
    db.session.commit()
    flash("Korrieri u arkivua.", "success")
    return redirect(url_for("couriers.index"))


@couriers_bp.route("/<int:courier_id>/tariff", methods=["POST"])
@login_required
def tariff(courier_id):
    require_permission("manage_couriers")
    business = current_business()
    courier = db.session.get(Courier, courier_id)
    if not courier or courier.business_id != business.id:
        abort(404)
    city = request.form.get("city", "").strip()
    try:
        delivery = valid_money("delivery_fee")
        returns = valid_money("return_fee")
    except ValueError:
        flash("Tarifa është e pavlefshme.", "error")
        return redirect(url_for("couriers.edit", courier_id=courier.id))
    if not city:
        flash("Qyteti është i detyrueshëm.", "error")
        return redirect(url_for("couriers.edit", courier_id=courier.id))
    tariff = CourierTariff.query.filter_by(
        business_id=business.id, courier_id=courier.id, city=city
    ).first()
    if tariff:
        tariff.delivery_fee = delivery
        tariff.return_fee = returns
        tariff.active = True
    else:
        db.session.add(CourierTariff(
            business_id=business.id, courier_id=courier.id, city=city,
            delivery_fee=delivery, return_fee=returns,
        ))
    db.session.commit()
    flash("Tarifa u ruajt.", "success")
    return redirect(url_for("couriers.edit", courier_id=courier.id))
