from io import BytesIO, StringIO
import csv
from datetime import datetime, timedelta, timezone
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response, send_file
from flask_login import login_required, current_user
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from ..extensions import db
from ..models import BusinessSettings, Shipment, ShipmentHistory, Order, Courier
from ..export_utils import safe_row
from ..timeutils import business_timezone, local_midnight_to_utc_naive
from ..tenant import current_business, require_permission
from ..shipment_service import ShipmentError, active_courier, create_shipment, shippable_orders
from ..order_status_service import OrderTransitionError, sync_order_with_shipment

shipments_bp = Blueprint("shipments", __name__, url_prefix="/shipments")

VALID_STATUSES = {"pending", "handed_to_courier", "in_transit", "delivered", "failed", "returned", "cancelled"}


@shipments_bp.route("/")
@login_required
def index():
    require_permission("view_shipments")
    business = current_business()
    status = request.args.get("status", "").strip()
    q = request.args.get("q", "").strip()
    query = Shipment.query.filter_by(business_id=business.id)
    if status:
        query = query.filter_by(status=status)
    if q:
        query = query.join(Order).join(Order.customer).filter(or_(
            Shipment.tracking_number.ilike(f"%{q}%"),
            Order.order_number.ilike(f"%{q}%"),
        ))
    page = max(request.args.get("page", 1, type=int), 1)
    shipments = query.order_by(Shipment.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template("shipments/index.html", shipments=shipments, status=status, q=q)


@shipments_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_shipments")
    business = current_business()
    couriers = Courier.query.filter_by(business_id=business.id, active=True).order_by(Courier.name).all()
    business_settings = BusinessSettings.query.filter_by(business_id=business.id).first()
    default_courier_id = (
        business_settings.default_courier_id
        if business_settings and any(item.id == business_settings.default_courier_id for item in couriers)
        else None
    )
    orders = shippable_orders(business.id)
    if request.method == "POST":
        try:
            order = db.session.get(Order, int(request.form["order_id"]))
            courier = active_courier(business.id, int(request.form["courier_id"]))
        except (KeyError, ValueError):
            abort(400)
        if not order or order.business_id != business.id or courier is None:
            abort(404)
        if not request.form.get("tracking_number", "").strip():
            flash("Numri i gjurmimit është i detyrueshëm.", "error")
            return render_template(
                "shipments/form.html",
                orders=orders,
                couriers=couriers,
                default_courier_id=default_courier_id,
            )
        try:
            create_shipment(business.id, order, courier,
                            request.form.get("tracking_number"), request.form.get("notes", ""))
            db.session.commit()
        except ShipmentError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return redirect(url_for("shipments.index"))
        except IntegrityError:
            db.session.rollback()
            flash("Dërgesa nuk u krijua për shkak të një numri të përsëritur.", "error")
            return redirect(url_for("shipments.index"))
        flash("Dërgesa u krijua.", "success")
        return redirect(url_for("shipments.index"))
    return render_template(
        "shipments/form.html",
        orders=orders,
        couriers=couriers,
        default_courier_id=default_courier_id,
    )


MAX_BULK_SHIPMENTS = 100


def _int_ids(values):
    ids = []
    for value in values:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    return list(dict.fromkeys(ids))[:MAX_BULK_SHIPMENTS]


@shipments_bp.route("/bulk", methods=["GET", "POST"])
@login_required
def bulk():
    """Assign a courier and tracking number to several orders at once.

    The whole batch is validated first and saved in one transaction: either
    every shipment is created or none is.
    """
    require_permission("manage_shipments")
    business = current_business()
    source = request.form if request.method == "POST" else request.args
    requested = _int_ids(source.getlist("order_id"))
    orders = shippable_orders(business.id, requested) if requested else []
    couriers = Courier.query.filter_by(business_id=business.id, active=True).order_by(Courier.name).all()
    settings = BusinessSettings.query.filter_by(business_id=business.id).first()
    default_courier_id = (
        settings.default_courier_id
        if settings and any(item.id == settings.default_courier_id for item in couriers)
        else None
    )
    skipped = len(requested) - len(orders)
    if not orders:
        flash("Asnjë nga porositë e zgjedhura nuk mund të dërgohet (duhet të jenë të konfirmuara dhe pa dërgesë).", "error")
        return redirect(url_for("orders.index"))
    values = {}
    errors = {}
    if request.method == "POST":
        seen = set()
        for order in orders:
            courier_id = request.form.get(f"courier_{order.id}", "")
            tracking = request.form.get(f"tracking_{order.id}", "").strip()
            values[order.id] = {"courier_id": courier_id, "tracking": tracking}
            courier = active_courier(business.id, courier_id)
            key = (courier.id if courier else None, tracking)
            if tracking and key in seen:
                errors[order.id] = "I njëjti numër gjurmimi përsëritet në këtë listë."
                continue
            seen.add(key)
            try:
                create_shipment(business.id, order, courier, tracking, request.form.get("notes", ""))
            except ShipmentError as exc:
                errors[order.id] = str(exc)
        if not errors:
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Dërgesat nuk u krijuan: një numër gjurmimi u përdor ndërkohë. Provoni përsëri.", "error")
            else:
                flash(f"U krijuan {len(orders)} dërgesa.", "success")
                return redirect(url_for("shipments.index"))
        else:
            db.session.rollback()
            flash("Asnjë dërgesë nuk u krijua. Korrigjoni rreshtat e shënuar.", "error")
            orders = shippable_orders(business.id, [order.id for order in orders])
    return render_template(
        "shipments/bulk.html", orders=orders, couriers=couriers,
        default_courier_id=default_courier_id, values=values, errors=errors, skipped=skipped,
    )


@shipments_bp.route("/<int:shipment_id>/status", methods=["POST"])
@login_required
def update_status(shipment_id):
    require_permission("manage_shipments")
    business = current_business()
    shipment = db.session.get(Shipment, shipment_id)
    if not shipment or shipment.business_id != business.id:
        abort(404)
    status = request.form.get("status")
    if status not in VALID_STATUSES:
        flash("Status i pavlefshëm.", "error")
        return redirect(url_for("shipments.index"))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if status in {"handed_to_courier", "in_transit"} and not shipment.shipped_at:
        shipment.shipped_at = now
    try:
        sync_order_with_shipment(shipment, status, current_user.id)
    except OrderTransitionError as exc:
        db.session.rollback()
        flash(f"Statusi i dërgesës nuk u ndryshua: {exc}", "error")
        return redirect(url_for("shipments.index"))
    if status == "delivered":
        shipment.delivered_at = now
    shipment.status = status
    db.session.add(ShipmentHistory(shipment_id=shipment.id, status=status, note=request.form.get("note", "").strip()))
    db.session.commit()
    flash("Statusi i dërgesës u përditësua.", "success")
    return redirect(url_for("shipments.index"))


@shipments_bp.route("/manifest")
@login_required
def manifest():
    require_permission("view_shipments")
    business = current_business()
    zone = business_timezone(business)
    date_text = request.args.get("date") or datetime.now(timezone.utc).astimezone(zone).strftime("%Y-%m-%d")
    try:
        day = datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError:
        abort(400)
    # The manifest day is the business's local day, stored timestamps are UTC.
    start = local_midnight_to_utc_naive(day, zone)
    end = local_midnight_to_utc_naive(day + timedelta(days=1), zone)
    shipments = Shipment.query.filter(
        Shipment.business_id == business.id,
        Shipment.created_at >= start,
        Shipment.created_at < end,
    ).order_by(Shipment.courier_id, Shipment.tracking_number).all()
    return render_template("shipments/manifest.html", shipments=shipments, date_text=date_text, business=business)


def export_rows(business):
    shipments = Shipment.query.filter_by(business_id=business.id).order_by(Shipment.created_at.desc()).all()
    return [[
        "Tracking", "Porosia", "Korrieri", "Klienti", "Telefoni", "Statusi",
        "Dërguar më", "Dorëzuar më", "Totali",
    ]] + [safe_row([
        s.tracking_number, s.order.order_number, s.courier.name,
        s.order.customer.name, s.order.customer.phone, s.status,
        s.shipped_at.isoformat() if s.shipped_at else "",
        s.delivered_at.isoformat() if s.delivered_at else "",
        str(s.order.total),
    ]) for s in shipments]


@shipments_bp.route("/export/csv")
@login_required
def export_csv():
    require_permission("view_shipments", "export_business_data")
    business = current_business()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerows(export_rows(business))
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=dregesat.csv"})


@shipments_bp.route("/export/xlsx")
@login_required
def export_xlsx():
    require_permission("view_shipments", "export_business_data")
    business = current_business()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Dërgesat"
    for row in export_rows(business):
        sheet.append(row)
    for column in sheet.columns:
        column[0].font = Font(bold=True)
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name="dregesat.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
