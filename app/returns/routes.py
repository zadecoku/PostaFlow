from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from ..extensions import db
from ..models import ReturnRecord, ReturnItem, Shipment, ShipmentHistory, InventoryMovement
from ..tenant import current_business, require_permission
from ..financial.service import money
from ..inventory_service import adjust as inventory_adjust

returns_bp = Blueprint("returns", __name__, url_prefix="/returns")


@returns_bp.route("/")
@login_required
def index():
    require_permission("view_returns")
    business = current_business()
    status = request.args.get("status", "").strip()
    query = ReturnRecord.query.filter_by(business_id=business.id)
    if status:
        query = query.filter_by(restock_status=status)
    page = max(request.args.get("page", 1, type=int), 1)
    records = query.order_by(ReturnRecord.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template("returns/index.html", records=records, status=status)


@returns_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_returns")
    business = current_business()
    shipments = Shipment.query.filter(
        Shipment.business_id == business.id,
        Shipment.status.in_(["returned", "failed", "delivered"]),
    ).order_by(Shipment.created_at.desc()).all()
    existing_ids = {row[0] for row in db.session.query(ReturnRecord.shipment_id).filter_by(business_id=business.id).all()}
    shipments = [shipment for shipment in shipments if shipment.id not in existing_ids]
    if request.method == "POST":
        try:
            shipment = db.session.get(Shipment, int(request.form["shipment_id"]))
            shipping_expense = Decimal(request.form.get("shipping_expense", "0"))
        except (KeyError, ValueError, InvalidOperation):
            flash("Të dhënat e kthimit nuk janë të vlefshme.", "error")
            return render_template("returns/form.html", shipments=shipments)
        if not shipment or shipment.business_id != business.id:
            abort(404)
        if shipping_expense < 0:
            flash("Shpenzimi i transportit nuk mund të jetë negativ.", "error")
            return render_template("returns/form.html", shipments=shipments)
        reason = request.form.get("reason", "").strip()
        if not reason:
            flash("Arsyeja e kthimit është e detyrueshme.", "error")
            return render_template("returns/form.html", shipments=shipments)
        record = ReturnRecord(
            business_id=business.id, shipment_id=shipment.id, order_id=shipment.order_id,
            reason=reason, shipping_expense=shipping_expense,
            product_condition=request.form.get("product_condition", "unknown"),
            refund_status=request.form.get("refund_status", "not_requested"),
            notes=request.form.get("notes", "").strip(),
        )
        shipment.status = "returned"
        db.session.add(record)
        db.session.flush()
        for item in shipment.order.items:
            quantity_text = request.form.get(f"return_qty_{item.id}", "0")
            try:
                quantity = int(quantity_text)
            except ValueError:
                quantity = 0
            if quantity < 0 or quantity > item.quantity:
                db.session.rollback()
                flash("Sasia e kthimit është jashtë limitit të porosisë.", "error")
                return render_template("returns/form.html", shipments=shipments)
            if quantity:
                db.session.add(ReturnItem(
                    return_record_id=record.id,
                    order_item_id=item.id,
                    quantity=quantity,
                    refund_amount=money(item.unit_price_snapshot) * quantity,
                ))
        db.session.add(ShipmentHistory(
            shipment_id=shipment.id, status="returned", note=f"Kthim i regjistruar: {reason}"
        ))
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Ky dërgesë ka tashmë një kthim të regjistruar.", "error")
            return redirect(url_for("returns.index"))
        flash("Kthimi u regjistrua.", "success")
        return redirect(url_for("returns.index"))
    return render_template("returns/form.html", shipments=shipments)


@returns_bp.route("/<int:return_id>/approve", methods=["POST"])
@login_required
def approve(return_id):
    require_permission("manage_returns")
    business = current_business()
    record = db.session.get(ReturnRecord, return_id)
    if not record or record.business_id != business.id:
        abort(404)
    physically_received = request.form.get("physically_received") == "yes"
    condition = request.form.get("product_condition", record.product_condition)
    if condition not in {"resalable", "damaged", "unknown", "missing"}:
        flash("Gjendja e produktit është e pavlefshme.", "error")
        return redirect(url_for("returns.index"))
    record.physically_received = physically_received
    record.received_at = datetime.now(timezone.utc).replace(tzinfo=None) if physically_received else None
    record.product_condition = condition
    record.refund_status = request.form.get("refund_status", record.refund_status)
    if physically_received and condition == "resalable" and request.form.get("restock") == "yes":
        if not record.restock_approved:
            record.restock_approved = True
            record.restock_status = "approved"
            if record.order.status != "returned":
                for item in record.order.items:
                    if record.items:
                        returned_quantity = sum(
                            return_item.quantity for return_item in record.items
                            if return_item.order_item_id == item.id
                        )
                        for return_item in record.items:
                            if return_item.order_item_id == item.id:
                                eligible_quantity = return_item.quantity - return_item.restocked_quantity
                                if eligible_quantity > 0:
                                    inventory_adjust(
                                        business.id,
                                        item.product_id,
                                        eligible_quantity,
                                        0,
                                        current_user.id,
                                        "resellable_product_return",
                                        f"Kthim i riprodhueshëm për {record.order.order_number}",
                                        variant_id=item.variant_id,
                                        reference_type="return",
                                        reference_id=record.id,
                                    )
                                return_item.restocked_quantity += eligible_quantity
                    else:
                        returned_quantity = item.quantity
                        inventory_adjust(
                            business.id,
                            item.product_id,
                            returned_quantity,
                            0,
                            current_user.id,
                            "resellable_product_return",
                            f"Kthim i riprodhueshëm për {record.order.order_number}",
                            variant_id=item.variant_id,
                            reference_type="return",
                            reference_id=record.id,
                        )
        else:
            record.restock_status = "approved"
    elif physically_received and condition != "resalable":
        record.restock_status = "rejected"
        record.restock_approved = False
    else:
        record.restock_status = "pending"
        record.restock_approved = False
    db.session.commit()
    flash("Vendimi për kthimin u ruajt.", "success")
    return redirect(url_for("returns.index"))
