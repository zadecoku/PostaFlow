from io import BytesIO, StringIO
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
import csv
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required
from openpyxl import load_workbook
from ..extensions import db
from ..models import Courier, CourierSettlement, SettlementItem, Order, Shipment
from ..tenant import current_business, require_permission

reconciliation_bp = Blueprint("reconciliation", __name__, url_prefix="/reconciliation")

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
GENERIC_IMPORT_ERROR = "Skedari i importit përmban vlera të pavlefshme (numra, data ose ID). Kontrolloni formatin dhe provoni përsëri."


class ReconciliationError(ValueError):
    """Validation error whose (Albanian) message is safe to show to the user."""


def parse_decimal(value, field_name="vlerë"):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise ReconciliationError(f"{field_name} është e pavlefshme")
    if not amount.is_finite() or amount < 0:
        raise ReconciliationError(f"{field_name} nuk mund të jetë negative")
    return amount.quantize(Decimal("0.01"))


@reconciliation_bp.route("/")
@login_required
def index():
    require_permission("view_settlements")
    business = current_business()
    page = max(request.args.get("page", 1, type=int), 1)
    settlements = CourierSettlement.query.filter_by(business_id=business.id).order_by(CourierSettlement.settlement_date.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template("reconciliation/index.html", settlements=settlements)


@reconciliation_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_settlements")
    business = current_business()
    couriers = Courier.query.filter_by(business_id=business.id, active=True).all()
    delivered_orders = Order.query.filter_by(business_id=business.id, status="delivered").order_by(Order.created_at.desc()).all()
    if request.method == "POST":
        try:
            courier = db.session.get(Courier, int(request.form["courier_id"]))
            settlement_date = datetime.strptime(request.form["settlement_date"], "%Y-%m-%d").date()
            commission = parse_decimal(request.form.get("commission_amount", "0"), "Komisioni")
            shipping = parse_decimal(request.form.get("shipping_deductions", "0"), "Zbritja e transportit")
            other = parse_decimal(request.form.get("other_deductions", "0"), "Zbritjet e tjera")
        except (KeyError, ValueError, InvalidOperation):
            flash("Të dhënat e rakordimit janë të pavlefshme.", "error")
            return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)
        if not courier or courier.business_id != business.id:
            abort(404)
        settlement_number = request.form.get("settlement_number", "").strip()
        if not settlement_number:
            flash("Numri i rakordimit është i detyrueshëm.", "error")
            return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)
        if CourierSettlement.query.filter_by(business_id=business.id, settlement_number=settlement_number).first():
            flash("Ky numër rakordimi ekziston tashmë.", "error")
            return redirect(url_for("reconciliation.index"))
        order_ids = request.form.getlist("order_id")
        if not order_ids:
            flash("Zgjidhni të paktën një porosi.", "error")
            return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)
        settlement = CourierSettlement(
            business_id=business.id, courier_id=courier.id, settlement_number=settlement_number,
            settlement_date=settlement_date, status="draft", notes=request.form.get("notes", "").strip(),
            commission_amount=commission, shipping_deductions=shipping, other_deductions=other,
        )
        db.session.add(settlement)
        db.session.flush()
        expected_total = collected_total = transferred_total = Decimal("0")
        seen = set()
        try:
            for order_text in order_ids:
                order_id = int(order_text)
                if order_id in seen:
                    raise ReconciliationError("Një porosi u zgjodh dy herë.")
                seen.add(order_id)
                order = db.session.get(Order, order_id)
                if not order or order.business_id != business.id or order.status != "delivered":
                    abort(404)
                collected_text = request.form.get(f"collected_{order_id}", "0")
                transferred_text = request.form.get(f"transferred_{order_id}", "0")
                collected = parse_decimal(collected_text, "Pagesa e arkëtuar")
                transferred = parse_decimal(transferred_text, "Pagesa e transferuar")
                expected = order.total
                db.session.add(SettlementItem(
                    settlement_id=settlement.id, order_id=order.id,
                    expected_amount=expected, collected_amount=collected, transferred_amount=transferred,
                ))
                expected_total += expected
                collected_total += collected
                transferred_total += transferred
        except ReconciliationError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)
        except ValueError:
            db.session.rollback()
            flash("Të dhënat e rakordimit janë të pavlefshme.", "error")
            return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)
        settlement.expected_amount = expected_total
        settlement.collected_amount = collected_total
        settlement.transferred_amount = transferred_total
        settlement.discrepancy_amount = collected_total - transferred_total - commission - shipping - other
        settlement.status = "settled" if settlement.discrepancy_amount == 0 else "partial"
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Rakordimi nuk u ruajt. Kontrolloni numrin dhe porositë.", "error")
            return redirect(url_for("reconciliation.index"))
        flash("Rakordimi u ruajt.", "success")
        return redirect(url_for("reconciliation.index"))
    return render_template("reconciliation/form.html", couriers=couriers, delivered_orders=delivered_orders)


@reconciliation_bp.route("/<int:settlement_id>")
@login_required
def detail(settlement_id):
    require_permission("view_settlements")
    business = current_business()
    settlement = db.session.get(CourierSettlement, settlement_id)
    if not settlement or settlement.business_id != business.id:
        abort(404)
    return render_template("reconciliation/detail.html", settlement=settlement)


@reconciliation_bp.route("/import", methods=["POST"])
@login_required
def import_csv():
    require_permission("manage_settlements")
    business = current_business()
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Zgjidhni një skedar CSV ose Excel.", "error")
        return redirect(url_for("reconciliation.index"))
    try:
        rows = []
        content = file.read(MAX_IMPORT_BYTES + 1)
        if len(content) > MAX_IMPORT_BYTES:
            raise ReconciliationError("Skedari është më i madh se 2 MB.")
        if file.filename.lower().endswith(".csv"):
            rows = list(csv.DictReader(StringIO(content.decode("utf-8-sig"))))
        elif file.filename.lower().endswith(".xlsx"):
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
            sheet = workbook.active
            headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
            rows = []
            for row in sheet.iter_rows(min_row=2):
                if len(rows) > MAX_IMPORT_ROWS:
                    break
                rows.append(dict(zip(headers, [cell.value for cell in row])))
        else:
            raise ReconciliationError("Formati i skedarit duhet të jetë CSV ose XLSX.")
        if len(rows) > MAX_IMPORT_ROWS:
            raise ReconciliationError(f"Importi lejon deri në {MAX_IMPORT_ROWS} rreshta.")
        required = {"settlement_number", "courier_id", "settlement_date", "order_id", "collected_amount", "transferred_amount"}
        if not rows or not required.issubset(set(rows[0].keys())):
            raise ReconciliationError("Kolonat e kërkuara: settlement_number, courier_id, settlement_date, order_id, collected_amount, transferred_amount.")
        groups = {}
        for row in rows:
            number = str(row["settlement_number"]).strip()
            groups.setdefault(number, []).append(row)
        for number, group in groups.items():
            if CourierSettlement.query.filter_by(business_id=business.id, settlement_number=number).first():
                raise ReconciliationError(f"Rakordimi {number} ekziston tashmë.")
            first = group[0]
            courier = db.session.get(Courier, int(first["courier_id"]))
            if not courier or courier.business_id != business.id:
                raise ReconciliationError("Korrieri nuk i përket këtij biznesi.")
            settlement_date = datetime.strptime(str(first["settlement_date"])[:10], "%Y-%m-%d").date()
            settlement = CourierSettlement(
                business_id=business.id, courier_id=courier.id, settlement_number=number,
                settlement_date=settlement_date, status="draft",
                commission_amount=parse_decimal(first.get("commission_amount", "0"), "Komisioni"),
                shipping_deductions=parse_decimal(first.get("shipping_deductions", "0"), "Transporti"),
                other_deductions=parse_decimal(first.get("other_deductions", "0"), "Zbritjet"),
            )
            db.session.add(settlement)
            db.session.flush()
            expected_total = collected_total = transferred_total = Decimal("0")
            seen = set()
            for row in group:
                order = db.session.get(Order, int(row["order_id"]))
                if not order or order.business_id != business.id or order.status != "delivered":
                    raise ReconciliationError("Një porosi importi nuk është e vlefshme për këtë biznes.")
                if order.id in seen:
                    raise ReconciliationError(f"Porosia {order.id} përsëritet në të njëjtin rakordim.")
                seen.add(order.id)
                collected = parse_decimal(row["collected_amount"], "Pagesa e arkëtuar")
                transferred = parse_decimal(row["transferred_amount"], "Pagesa e transferuar")
                db.session.add(SettlementItem(
                    settlement_id=settlement.id, order_id=order.id,
                    expected_amount=order.total, collected_amount=collected, transferred_amount=transferred,
                ))
                expected_total += order.total
                collected_total += collected
                transferred_total += transferred
            settlement.expected_amount = expected_total
            settlement.collected_amount = collected_total
            settlement.transferred_amount = transferred_total
            settlement.discrepancy_amount = collected_total - transferred_total - settlement.commission_amount - settlement.shipping_deductions - settlement.other_deductions
            settlement.status = "settled" if settlement.discrepancy_amount == 0 else "partial"
        db.session.commit()
        flash("Importi i rakordimit u përfundua.", "success")
    except ReconciliationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except (ValueError, InvalidOperation, csv.Error, KeyError, TypeError):
        db.session.rollback()
        flash(GENERIC_IMPORT_ERROR, "error")
    except Exception:
        db.session.rollback()
        flash("Skedari i importit nuk mund të validohej.", "error")
    return redirect(url_for("reconciliation.index"))
