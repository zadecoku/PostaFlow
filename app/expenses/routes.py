from io import BytesIO, StringIO
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import csv
import os
from uuid import uuid4
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app, Response, send_from_directory
from flask_login import login_required, current_user
from sqlalchemy import func, or_
from openpyxl import Workbook
from ..extensions import db
from ..models import Expense, FinancialAuditLog
from ..export_utils import safe_row
from ..tenant import current_business, require_permission

expenses_bp = Blueprint("expenses", __name__, url_prefix="/expenses")

CATEGORIES = [
    "Produktet", "Ambalazhimi", "Reklamimi", "Marketingu",
    "Shërbime korrieri", "Transporti i kthimeve", "Qiraja",
    "Paga", "Shërbimet komunale", "Abonimet softuerike", "Tjetër",
]
PAYMENT_METHODS = ["Para në dorë", "Kartë", "Bankë", "COD", "Tjetër"]
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
# Magic bytes: the content must match the extension (not only the file name).
DOCUMENT_SIGNATURES = {
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}


def clean_download_name(name, suffix=""):
    """Keep the user's file name for downloads, minus paths and control characters."""
    base = Path(str(name or "").replace("\\", "/")).name
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '"<>|:*?')
    base = base.strip(" .")[:150]
    return base or f"dokument{suffix}"


def parse_decimal(value):
    try:
        amount = Decimal(str(value).strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, AttributeError):
        raise ValueError("Shuma është e pavlefshme.")
    if not amount.is_finite() or amount < 0:
        raise ValueError("Shuma nuk mund të jetë negative.")
    return amount


def audit(business_id, entity_id, action, details):
    db.session.add(FinancialAuditLog(
        business_id=business_id,
        user_id=current_user.id if current_user.is_authenticated else None,
        entity_type="expense",
        entity_id=entity_id,
        action=action,
        details=details,
    ))


def save_document(file, business_id):
    if not file or not file.filename:
        return None, None
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Dokumenti duhet të jetë PDF, PNG, JPG ose JPEG.")
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > 5 * 1024 * 1024:
        raise ValueError("Dokumenti nuk mund të kalojë 5 MB.")
    header = file.stream.read(8)
    file.stream.seek(0)
    if not header.startswith(DOCUMENT_SIGNATURES[suffix]):
        raise ValueError("Përmbajtja e dokumentit nuk përputhet me llojin e skedarit.")
    folder = Path(current_app.instance_path) / "uploads" / str(business_id)
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{suffix}"
    file.save(folder / stored_name)
    return str(Path("uploads") / str(business_id) / stored_name).replace("\\", "/"), clean_download_name(file.filename, suffix)


@expenses_bp.route("/")
@login_required
def index():
    require_permission("view_expenses")
    business = current_business()
    search = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    month = request.args.get("month", "").strip()
    query = Expense.query.filter_by(business_id=business.id, active=True)
    if search:
        query = query.filter(or_(Expense.description.ilike(f"%{search}%"), Expense.supplier.ilike(f"%{search}%"), Expense.reference.ilike(f"%{search}%")))
    if category:
        query = query.filter_by(category=category)
    if month:
        try:
            month_start = datetime.strptime(month + "-01", "%Y-%m-%d").date()
        except ValueError:
            abort(400)
        if month_start.month == 12:
            month_end = date(month_start.year + 1, 1, 1)
        else:
            month_end = date(month_start.year, month_start.month + 1, 1)
        query = query.filter(Expense.expense_date >= month_start, Expense.expense_date < month_end)
    page = max(request.args.get("page", 1, type=int), 1)
    expenses = query.order_by(Expense.expense_date.desc(), Expense.id.desc()).paginate(page=page, per_page=20, error_out=False)
    category_totals = db.session.query(Expense.category, func.sum(Expense.amount)).filter(
        Expense.business_id == business.id, Expense.active.is_(True)
    ).group_by(Expense.category).all()
    return render_template(
        "expenses/index.html", expenses=expenses, search=search, category=category,
        month=month, categories=CATEGORIES, category_totals=category_totals,
    )


@expenses_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_expenses")
    business = current_business()
    if request.method == "POST":
        try:
            amount = parse_decimal(request.form.get("amount", ""))
            expense_date = datetime.strptime(request.form.get("expense_date", ""), "%Y-%m-%d").date()
        except (ValueError, InvalidOperation):
            flash("Shuma ose data e shpenzimit është e pavlefshme.", "error")
            return render_template("expenses/form.html", categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "")
        payment_method = request.form.get("payment_method", "")
        if not description or category not in CATEGORIES or payment_method not in PAYMENT_METHODS:
            flash("Përshkrimi, kategorija dhe mënyra e pagesës janë të detyrueshme.", "error")
            return render_template("expenses/form.html", categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        try:
            document_path, original_name = save_document(request.files.get("document"), business.id)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("expenses/form.html", categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        expense = Expense(
            business_id=business.id, description=description, category=category,
            amount=amount, currency=business.currency, expense_date=expense_date,
            payment_method=payment_method, supplier=request.form.get("supplier", "").strip() or None,
            reference=request.form.get("reference", "").strip() or None,
            notes=request.form.get("notes", "").strip() or None,
            document_path=document_path, original_name=original_name,
        )
        db.session.add(expense)
        db.session.flush()
        audit(business.id, expense.id, "created", f"Amount={amount}")
        db.session.commit()
        flash("Shpenzimi u regjistrua.", "success")
        return redirect(url_for("expenses.index"))
    return render_template("expenses/form.html", categories=CATEGORIES, payment_methods=PAYMENT_METHODS)


@expenses_bp.route("/<int:expense_id>/edit", methods=["GET", "POST"])
@login_required
def edit(expense_id):
    require_permission("manage_expenses")
    business = current_business()
    expense = db.session.get(Expense, expense_id)
    if not expense or expense.business_id != business.id:
        abort(404)
    if request.method == "POST":
        try:
            amount = parse_decimal(request.form.get("amount", ""))
            expense_date = datetime.strptime(request.form.get("expense_date", ""), "%Y-%m-%d").date()
        except (ValueError, InvalidOperation):
            flash("Shuma ose data e shpenzimit është e pavlefshme.", "error")
            return render_template("expenses/form.html", expense=expense, categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        category = request.form.get("category", "")
        payment_method = request.form.get("payment_method", "")
        description = request.form.get("description", "").strip()
        if not description or category not in CATEGORIES or payment_method not in PAYMENT_METHODS:
            flash("Përshkrimi, kategorija dhe mënyra e pagesës janë të detyrueshme.", "error")
            return render_template("expenses/form.html", expense=expense, categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        try:
            document_path, original_name = save_document(request.files.get("document"), business.id)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("expenses/form.html", expense=expense, categories=CATEGORIES, payment_methods=PAYMENT_METHODS)
        old_amount = expense.amount
        expense.description = description
        expense.category = category
        expense.amount = amount
        expense.expense_date = expense_date
        expense.payment_method = payment_method
        expense.supplier = request.form.get("supplier", "").strip() or None
        expense.reference = request.form.get("reference", "").strip() or None
        expense.notes = request.form.get("notes", "").strip() or None
        if document_path:
            expense.document_path = document_path
            expense.original_name = original_name
        audit(business.id, expense.id, "updated", f"OldAmount={old_amount};Amount={amount}")
        db.session.commit()
        flash("Shpenzimi u përditësua.", "success")
        return redirect(url_for("expenses.index"))
    return render_template("expenses/form.html", expense=expense, categories=CATEGORIES, payment_methods=PAYMENT_METHODS)


@expenses_bp.route("/<int:expense_id>/archive", methods=["POST"])
@login_required
def archive(expense_id):
    require_permission("manage_expenses")
    business = current_business()
    expense = db.session.get(Expense, expense_id)
    if not expense or expense.business_id != business.id:
        abort(404)
    expense.active = False
    audit(business.id, expense.id, "archived", "Expense archived")
    db.session.commit()
    flash("Shpenzimi u arkivua.", "success")
    return redirect(url_for("expenses.index"))


@expenses_bp.route("/document/<int:expense_id>")
@login_required
def document(expense_id):
    require_permission("view_expenses")
    business = current_business()
    expense = db.session.get(Expense, expense_id)
    if not expense or expense.business_id != business.id or not expense.document_path:
        abort(404)
    return send_from_directory(current_app.instance_path, expense.document_path, as_attachment=True, download_name=clean_download_name(expense.original_name, Path(expense.document_path).suffix))


def expense_export_rows(business):
    rows = Expense.query.filter_by(business_id=business.id, active=True).order_by(Expense.expense_date.desc()).all()
    return [["Data", "Përshkrimi", "Kategoria", "Shuma", "Monedha", "Pagesa", "Furnitori", "Referenca", "Shënime"]] + [
        safe_row([r.expense_date.isoformat(), r.description, r.category, str(r.amount), r.currency, r.payment_method, r.supplier or "", r.reference or "", r.notes or ""])
        for r in rows
    ]


@expenses_bp.route("/export/csv")
@login_required
def export_csv():
    require_permission("view_expenses", "export_business_data")
    business = current_business()
    output = StringIO()
    csv.writer(output).writerows(expense_export_rows(business))
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=shpenzimet.csv"})


@expenses_bp.route("/export/xlsx")
@login_required
def export_xlsx():
    require_permission("view_expenses", "export_business_data")
    business = current_business()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Shpenzimet"
    for row in expense_export_rows(business):
        sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return Response(
        stream.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=shpenzimet.xlsx"},
    )
