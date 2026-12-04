from io import BytesIO, StringIO
import csv
from datetime import datetime, timezone
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response, send_file
from flask_login import login_required
from openpyxl import Workbook
from sqlalchemy import or_
from ..extensions import db
from ..models import BusinessSettings, Shipment, ShipmentHistory, Order, Courier
from ..tenant import current_business, require_permission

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
    existing_ids = [row[0] for row in db.session.query(Shipment.order_id).filter_by(business_id=business.id).all()]
    orders = Order.query.filter(
        Order.business_id == business.id,
        Order.status.in_(["confirmed", "preparing", "ready", "shipped"]),
        ~Order.id.in_(existing_ids),
    ).order_by(Order.created_at.desc()).all()
    if request.method == "POST":
        try:
            order = db.session.get(Order, int(request.form["order_id"]))
            courier = Courier.query.filter_by(
                id=int(request.form["courier_id"]),
                business_id=business.id,
                active=True,
            ).first()
        except (KeyError, ValueError):
            abort(400)
        if not order or order.business_id != business.id or courier is None:
            abort(404)
        tracking = request.form.get("tracking_number", "").strip()
        if not tracking:
            flash("Numri i gjurmimit është i detyrueshëm.", "error")
            return render_template(
                "shipments/form.html",
                orders=orders,
                couriers=couriers,
                default_courier_id=default_courier_id,
            )
        if Shipment.query.filter_by(business_id=business.id, order_id=order.id).first():
            flash("Kjo porosi ka tashmë një dërgesë.", "error")
            return redirect(url_for("shipments.index"))
        if Shipment.query.filter_by(business_id=business.id, courier_id=courier.id, tracking_number=tracking).first():
            flash("Ky numër gjurmimi përdoret tashmë.", "error")
            return redirect(url_for("shipments.index"))
        shipment = Shipment(
            business_id=business.id, order_id=order.id, courier_id=courier.id,
            tracking_number=tracking, status="pending", notes=request.form.get("notes", "").strip(),
        )
        db.session.add(shipment)
        db.session.flush()
        db.session.add(ShipmentHistory(shipment_id=shipment.id, status="pending", note="Dërgesa u krijua"))
        try:
            db.session.commit()
        except Exception:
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
    if status == "delivered":
        shipment.delivered_at = now
        shipment.order.status = "delivered"
        shipment.order.payment_status = "collected"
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
    date_text = request.args.get("date", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    try:
        day = datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError:
        abort(400)
    start = datetime.combine(day, datetime.min.time())
    end = datetime.combine(day, datetime.max.time())
    shipments = Shipment.query.filter(
        Shipment.business_id == business.id,
        Shipment.created_at >= start,
        Shipment.created_at <= end,
    ).order_by(Shipment.courier_id, Shipment.tracking_number).all()
    return render_template("shipments/manifest.html", shipments=shipments, date_text=date_text, business=business)


def export_rows(business):
    shipments = Shipment.query.filter_by(business_id=business.id).order_by(Shipment.created_at.desc()).all()
    return [[
        "Tracking", "Porosia", "Korrieri", "Klienti", "Telefoni", "Statusi",
        "Dërguar më", "Dorëzuar më", "Totali",
    ]] + [[
        s.tracking_number, s.order.order_number, s.courier.name,
        s.order.customer.name, s.order.customer.phone, s.status,
        s.shipped_at.isoformat() if s.shipped_at else "",
        s.delivered_at.isoformat() if s.delivered_at else "",
        str(s.order.total),
    ] for s in shipments]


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
        column[0].font = column[0].font.copy(bold=True)
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name="dregesat.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
