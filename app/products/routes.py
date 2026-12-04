import json
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import csv
import os
from sqlalchemy import or_
from openpyxl import Workbook, load_workbook

from flask import Blueprint, Response, abort, current_app, render_template, request, redirect, url_for, flash, send_file, session
from flask_login import login_required, current_user
from ..extensions import db
from ..models import (
    Product, InventoryMovement, ProductCategory, Supplier, ProductVariant,
    BusinessSubscription,
)
from ..tenant import current_business, require_permission
from ..subscriptions.service import enforce_quota
from ..inventory_service import adjust as inventory_adjust, stock_units, unit_is_low

products_bp = Blueprint("products", __name__, url_prefix="/products")


@products_bp.route("/")
@login_required
def index():
    require_permission("view_products")
    business = current_business()
    search = request.args.get("q", "").strip()
    category_id = request.args.get("category", type=int)
    supplier_id = request.args.get("supplier", type=int)
    status = request.args.get("status", "active").strip()
    query = Product.query.filter_by(business_id=business.id)
    if status == "active":
        query = query.filter_by(active=True)
    elif status == "archived":
        query = query.filter_by(active=False)
    if search:
        query = query.filter(or_(Product.name.ilike(f"%{search}%"), Product.sku.ilike(f"%{search}%"), Product.barcode.ilike(f"%{search}%")))
    if category_id:
        category = db.session.get(ProductCategory, category_id)
        if not category or category.business_id != business.id:
            abort(404)
        query = query.filter_by(category_id=category_id)
    if supplier_id:
        supplier = db.session.get(Supplier, supplier_id)
        if not supplier or supplier.business_id != business.id:
            abort(404)
        query = query.filter_by(supplier_id=supplier_id)
    pagination = query.order_by(Product.name).paginate(
        page=max(request.args.get("page", 1, type=int), 1),
        per_page=25,
        error_out=False,
    )
    categories = ProductCategory.query.filter_by(business_id=business.id).order_by(ProductCategory.name).all()
    suppliers = Supplier.query.filter_by(business_id=business.id).order_by(Supplier.name).all()
    return render_template(
        "products/index.html",
        products=pagination.items,
        pagination=pagination,
        categories=categories,
        suppliers=suppliers,
        search=search,
        category_id=category_id,
        supplier_id=supplier_id,
        status=status,
    )


@products_bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    require_permission("manage_products")
    business = current_business()
    if request.method == "POST":
        category_id = request.form.get("category_id", type=int)
        supplier_id = request.form.get("supplier_id", type=int)
        category = db.session.get(ProductCategory, category_id) if category_id else None
        supplier = db.session.get(Supplier, supplier_id) if supplier_id else None
        if category_id and (not category or category.business_id != business.id):
            abort(403)
        if supplier_id and (not supplier or supplier.business_id != business.id):
            abort(403)
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
        enforce_quota(subscription, business.id, "product")
        try:
            purchase_cost = Decimal(request.form.get("purchase_cost", "0"))
            selling_price = Decimal(request.form["selling_price"])
            stock = int(request.form.get("stock", "0"))
            minimum = int(request.form.get("minimum_stock", "5"))
        except (InvalidOperation, ValueError):
            flash("Çmimet dhe sasitë duhet të jenë numra të vlefshëm.", "error")
            categories = ProductCategory.query.filter_by(business_id=business.id, active=True).order_by(ProductCategory.name).all()
            suppliers = Supplier.query.filter_by(business_id=business.id, active=True).order_by(Supplier.name).all()
            return render_template("products/form.html", product=None, categories=categories, suppliers=suppliers)
        if purchase_cost < 0 or selling_price < 0 or stock < 0 or minimum < 0:
            flash("Vlerat monetare dhe stokut nuk mund të jenë negative.", "error")
            return render_template("products/form.html")
        product = Product(
            business_id=business.id,
            name=request.form["name"].strip(),
            sku=request.form["sku"].strip(),
            barcode=request.form.get("barcode", "").strip() or None,
            description=request.form.get("description", "").strip() or None,
            category_id=category.id if category else None,
            supplier_id=supplier.id if supplier else None,
            purchase_cost=purchase_cost,
            selling_price=selling_price,
            stock_quantity=0,
            minimum_stock=minimum,
        )
        db.session.add(product)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("SKU ekziston tashmë në këtë punëtori.", "error")
            return render_template("products/form.html")
        if stock:
            inventory_adjust(
                business.id, product.id, stock, 0, current_user.id,
                "opening_balance", "Stok fillestar",
            )
            db.session.commit()
        flash("Produkti u shtua.", "success")
        return redirect(url_for("products.index"))
    return render_template("products/form.html")


@products_bp.route("/<int:product_id>")
@login_required
def detail(product_id):
    require_permission("view_products")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        abort(404)
    movements = InventoryMovement.query.filter_by(
        business_id=business.id,
        product_id=product.id,
    ).order_by(InventoryMovement.created_at.desc()).limit(100).all()
    variants = ProductVariant.query.filter_by(
        business_id=business.id,
        product_id=product.id,
        active=True,
    ).all()
    physical = sum((variant.physical_stock for variant in variants), 0) if variants else product.stock_quantity
    reserved = sum((variant.reserved_stock for variant in variants), 0) if variants else product.reserved_quantity
    margin = product.selling_price - product.purchase_cost
    margin_percent = (
        (margin / product.selling_price * 100) if product.selling_price else Decimal("0")
    )
    return render_template(
        "products/detail.html",
        product=product,
        variants=variants,
        movements=movements,
        physical=physical,
        reserved=reserved,
        available=physical - reserved,
        margin=margin,
        margin_percent=margin_percent,
    )


@products_bp.route("/inventory")
@login_required
def inventory():
    require_permission("view_products")
    business = current_business()
    search = request.args.get("q", "").strip()
    category_id = request.args.get("category", type=int)
    supplier_id = request.args.get("supplier", type=int)
    stock_status = request.args.get("stock_status", "").strip()
    query = Product.query.filter_by(business_id=business.id, active=True)
    if search:
        query = query.filter(or_(Product.name.ilike(f"%{search}%"), Product.sku.ilike(f"%{search}%")))
    if category_id:
        query = query.filter_by(category_id=category_id)
    if supplier_id:
        query = query.filter_by(supplier_id=supplier_id)
    products = query.order_by(Product.name).all()
    active_variants = ProductVariant.query.filter_by(
        business_id=business.id,
        active=True,
    ).count()
    physical = 0
    reserved = 0
    cost_value = Decimal("0")
    retail_value = Decimal("0")
    low_stock = []
    out_of_stock = []
    for product in products:
        variants = [variant for variant in product.variants if variant.active]
        if variants:
            product_physical = sum((variant.physical_stock for variant in variants), 0)
            product_reserved = sum((variant.reserved_stock for variant in variants), 0)
            product_cost = sum((Decimal(variant.purchase_cost) * variant.physical_stock for variant in variants), Decimal("0"))
            product_retail = sum((Decimal(variant.selling_price) * variant.physical_stock for variant in variants), Decimal("0"))
            product_low = any(
                unit_is_low(physical, reserved, minimum)
                for _, physical, reserved, minimum in stock_units(product)
            )
            product_out = all(variant.physical_stock - variant.reserved_stock <= 0 for variant in variants)
        else:
            product_physical = product.stock_quantity
            product_reserved = product.reserved_quantity
            product_cost = Decimal(product.purchase_cost) * product_physical
            product_retail = Decimal(product.selling_price) * product_physical
            product_low = unit_is_low(product_physical, product_reserved, product.minimum_stock)
            product_out = product_physical - product_reserved <= 0
        available = product_physical - product_reserved
        physical += product_physical
        reserved += product_reserved
        cost_value += product_cost
        retail_value += product_retail
        if product_low:
            low_stock.append(product)
        if product_out:
            out_of_stock.append(product)
        product.inventory_available = available
        product.inventory_physical = product_physical
        product.inventory_reserved = product_reserved
        product.inventory_low = product_low
        product.inventory_out = product_out
    if stock_status == "low":
        products = [product for product in products if product.inventory_low]
    elif stock_status == "out":
        products = [product for product in products if product.inventory_out]
    elif stock_status == "available":
        products = [product for product in products if not product.inventory_out]
    categories = ProductCategory.query.filter_by(business_id=business.id).order_by(ProductCategory.name).all()
    suppliers = Supplier.query.filter_by(business_id=business.id).order_by(Supplier.name).all()
    return render_template(
        "products/inventory.html",
        products=products,
        categories=categories,
        suppliers=suppliers,
        search=search,
        category_id=category_id,
        supplier_id=supplier_id,
        stock_status=stock_status,
        active_products=len([product for product in Product.query.filter_by(business_id=business.id, active=True).all()]),
        active_variants=active_variants,
        physical=physical,
        reserved=reserved,
        available=physical - reserved,
        cost_value=cost_value,
        retail_value=retail_value,
        low_count=len(low_stock),
        out_count=len(out_of_stock),
    )


@products_bp.route("/categories", methods=["GET", "POST"])
@login_required
def categories():
    require_permission("manage_products")
    business = current_business()
    if request.method == "POST":
        category_id = request.form.get("category_id", type=int)
        name = request.form.get("name", "").strip()
        if not name:
            flash("Vendosni emrin e kategorisë.", "error")
        elif category_id:
            category = db.session.get(ProductCategory, category_id)
            if not category or category.business_id != business.id:
                abort(403)
            existing = ProductCategory.query.filter(
                ProductCategory.business_id == business.id,
                ProductCategory.id != category.id,
                ProductCategory.name == name,
            ).first()
            if existing:
                flash("Ekziston një kategori tjetër me këtë emër.", "error")
            else:
                category.name = name
                db.session.commit()
                flash("Kategoria u përditësua.", "success")
                return redirect(url_for("products.categories"))
        elif ProductCategory.query.filter_by(business_id=business.id, name=name).first():
            flash("Kjo kategori ekziston tashmë.", "error")
        else:
            db.session.add(ProductCategory(business_id=business.id, name=name))
            db.session.commit()
            flash("Kategoria u krijua.", "success")
            return redirect(url_for("products.categories"))
    items = ProductCategory.query.filter_by(business_id=business.id).order_by(ProductCategory.name).all()
    counts = {item.id: Product.query.filter_by(business_id=business.id, category_id=item.id).count() for item in items}
    return render_template("products/categories.html", categories=items, counts=counts)


@products_bp.route("/categories/<int:category_id>/archive", methods=["POST"])
@login_required
def archive_category(category_id):
    require_permission("manage_products")
    business = current_business()
    category = db.session.get(ProductCategory, category_id)
    if not category or category.business_id != business.id:
        abort(404)
    category.active = False
    db.session.commit()
    flash("Kategoria u arkivua.", "success")
    return redirect(url_for("products.categories"))


@products_bp.route("/categories/<int:category_id>/restore", methods=["POST"])
@login_required
def restore_category(category_id):
    require_permission("manage_products")
    business = current_business()
    category = db.session.get(ProductCategory, category_id)
    if not category or category.business_id != business.id:
        abort(404)
    category.active = True
    db.session.commit()
    flash("Kategoria u rikthye.", "success")
    return redirect(url_for("products.categories"))


@products_bp.route("/suppliers", methods=["GET", "POST"])
@login_required
def suppliers():
    require_permission("manage_products")
    business = current_business()
    if request.method == "POST":
        supplier_id = request.form.get("supplier_id", type=int)
        name = request.form.get("name", "").strip()
        if not name:
            flash("Vendosni emrin e furnitorit.", "error")
        else:
            supplier = db.session.get(Supplier, supplier_id) if supplier_id else None
            if supplier_id and (not supplier or supplier.business_id != business.id):
                abort(403)
            if supplier is None:
                supplier = Supplier(business_id=business.id)
                db.session.add(supplier)
            supplier.name = name
            supplier.company_name = request.form.get("company_name", "").strip() or None
            supplier.contact_person = request.form.get("contact_person", "").strip() or None
            supplier.phone = request.form.get("phone", "").strip() or None
            supplier.email = request.form.get("email", "").strip().lower() or None
            supplier.country = request.form.get("country", "").strip() or None
            supplier.city = request.form.get("city", "").strip() or None
            supplier.address = request.form.get("address", "").strip() or None
            supplier.notes = request.form.get("notes", "").strip() or None
            db.session.commit()
            flash("Furnitori u ruajt.", "success")
            return redirect(url_for("products.suppliers"))
    items = Supplier.query.filter_by(business_id=business.id).order_by(Supplier.name).all()
    return render_template("products/suppliers.html", suppliers=items)


@products_bp.route("/suppliers/<int:supplier_id>/archive", methods=["POST"])
@login_required
def archive_supplier(supplier_id):
    require_permission("manage_products")
    business = current_business()
    supplier = db.session.get(Supplier, supplier_id)
    if not supplier or supplier.business_id != business.id:
        abort(404)
    supplier.active = False
    db.session.commit()
    flash("Furnitori u arkivua.", "success")
    return redirect(url_for("products.suppliers"))


@products_bp.route("/suppliers/<int:supplier_id>/restore", methods=["POST"])
@login_required
def restore_supplier(supplier_id):
    require_permission("manage_products")
    business = current_business()
    supplier = db.session.get(Supplier, supplier_id)
    if not supplier or supplier.business_id != business.id:
        abort(404)
    supplier.active = True
    db.session.commit()
    flash("Furnitori u rikthye.", "success")
    return redirect(url_for("products.suppliers"))


@products_bp.route("/<int:product_id>/variants", methods=["POST"])
@login_required
def create_variant(product_id):
    require_permission("manage_products")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        abort(404)
    attributes = {}
    for key in ("size", "color", "material", "model", "capacity", "other"):
        value = request.form.get(key, "").strip()
        if value:
            attributes[key] = value
    attributes_json = json.dumps(attributes, sort_keys=True, ensure_ascii=False)
    duplicate = ProductVariant.query.filter_by(
        product_id=product.id,
        attributes_json=attributes_json,
    ).first()
    if duplicate:
        flash("Kjo kombinim variantesh ekziston tashmë.", "error")
        return redirect(url_for("products.detail", product_id=product.id))
    sku = request.form.get("sku", "").strip() or None
    if sku and ProductVariant.query.filter_by(business_id=business.id, sku=sku).first():
        flash("Ky SKU varianti përdoret tashmë në këtë punëtori.", "error")
        return redirect(url_for("products.detail", product_id=product.id))
    try:
        purchase_cost = Decimal(request.form.get("purchase_cost", "0"))
        selling_price = Decimal(request.form["selling_price"])
        physical_stock = int(request.form.get("physical_stock", "0"))
        minimum_stock = int(request.form.get("minimum_stock", "5"))
    except (InvalidOperation, ValueError):
        flash("Të dhënat e variantit nuk janë të vlefshme.", "error")
        return redirect(url_for("products.detail", product_id=product.id))
    if physical_stock < 0 or minimum_stock < 0 or purchase_cost < 0 or selling_price < 0:
        flash("Stoku dhe çmimet nuk mund të jenë negative.", "error")
        return redirect(url_for("products.detail", product_id=product.id))
    variant = ProductVariant(
        business_id=business.id,
        product_id=product.id,
        sku=sku,
        barcode=request.form.get("barcode", "").strip() or None,
        attributes_json=attributes_json,
        purchase_cost=purchase_cost,
        selling_price=selling_price,
        physical_stock=0,
        reserved_stock=0,
        minimum_stock=minimum_stock,
    )
    db.session.add(variant)
    db.session.flush()
    if physical_stock:
        inventory_adjust(
            business.id, product.id, physical_stock, 0, current_user.id,
            "opening_balance", "Stok fillestar varianti",
            variant_id=variant.id,
        )
    db.session.commit()
    flash("Varianti u krijua.", "success")
    return redirect(url_for("products.detail", product_id=product.id))


@products_bp.route("/<int:product_id>/edit", methods=["GET", "POST"])
@login_required
def edit(product_id):
    require_permission("manage_products")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        abort(404)
    categories = ProductCategory.query.filter_by(business_id=business.id, active=True).order_by(ProductCategory.name).all()
    suppliers = Supplier.query.filter_by(business_id=business.id, active=True).order_by(Supplier.name).all()
    if request.method == "POST":
        product.name = request.form["name"].strip()
        product.sku = request.form["sku"].strip()
        product.barcode = request.form.get("barcode", "").strip() or None
        product.description = request.form.get("description", "").strip() or None
        category_id = request.form.get("category_id", type=int)
        supplier_id = request.form.get("supplier_id", type=int)
        category = db.session.get(ProductCategory, category_id) if category_id else None
        supplier = db.session.get(Supplier, supplier_id) if supplier_id else None
        if category_id and (not category or category.business_id != business.id):
            abort(403)
        if supplier_id and (not supplier or supplier.business_id != business.id):
            abort(403)
        try:
            product.purchase_cost = Decimal(request.form.get("purchase_cost", "0"))
            product.selling_price = Decimal(request.form["selling_price"])
            product.minimum_stock = int(request.form.get("minimum_stock", "5"))
        except (InvalidOperation, ValueError):
            flash("Çmimet dhe pragu i stokut nuk janë të vlefshëm.", "error")
            return render_template("products/form.html", product=product, categories=categories, suppliers=suppliers)
        product.category_id = category.id if category else None
        product.supplier_id = supplier.id if supplier else None
        db.session.commit()
        flash("Produkti u përditësua.", "success")
        return redirect(url_for("products.detail", product_id=product.id))
    return render_template("products/form.html", product=product, categories=categories, suppliers=suppliers)


@products_bp.route("/suppliers/<int:supplier_id>")
@login_required
def supplier_detail(supplier_id):
    require_permission("view_products")
    business = current_business()
    supplier = db.session.get(Supplier, supplier_id)
    if not supplier or supplier.business_id != business.id:
        abort(404)
    products = Product.query.filter_by(business_id=business.id, supplier_id=supplier.id).order_by(Product.name).all()
    return render_template("products/supplier_detail.html", supplier=supplier, products=products)


@products_bp.route("/<int:product_id>/archive", methods=["POST"])
@login_required
def archive(product_id):
    require_permission("manage_products")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        abort(404)
    product.active = False
    db.session.commit()
    flash("Produkti u arkivua.", "success")
    return redirect(url_for("products.index"))


@products_bp.route("/<int:product_id>/restore", methods=["POST"])
@login_required
def restore(product_id):
    require_permission("manage_products")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        abort(404)
    subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
    enforce_quota(subscription, business.id, "product")
    product.active = True
    db.session.commit()
    flash("Produkti u rikthye.", "success")
    return redirect(url_for("products.detail", product_id=product.id))


def _formula_safe(value):
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


@products_bp.route("/export.csv")
@login_required
def export_csv():
    require_permission("export_business_data")
    business = current_business()
    products = Product.query.filter_by(business_id=business.id).order_by(Product.name).all()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Product name", "Category", "SKU", "Barcode", "Description",
        "Purchase cost", "Selling price", "Supplier", "Stock quantity", "Low-stock threshold",
    ])
    for product in products:
        writer.writerow([
            _formula_safe(product.name),
            _formula_safe(product.category.name if product.category else ""),
            _formula_safe(product.sku),
            _formula_safe(product.barcode),
            _formula_safe(product.description),
            str(product.purchase_cost),
            str(product.selling_price),
            _formula_safe(product.supplier.name if product.supplier else ""),
            str(product.stock_quantity),
            str(product.minimum_stock),
        ])
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=produkte.csv"
    return response


@products_bp.route("/export.xlsx")
@login_required
def export_xlsx():
    require_permission("export_business_data")
    business = current_business()
    products = Product.query.filter_by(business_id=business.id).order_by(Product.name).all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Produktet"
    sheet.append([
        "Product name", "Category", "SKU", "Barcode", "Description",
        "Purchase cost", "Selling price", "Supplier", "Stock quantity", "Low-stock threshold",
    ])
    for product in products:
        sheet.append([
            _formula_safe(product.name),
            _formula_safe(product.category.name if product.category else ""),
            _formula_safe(product.sku),
            _formula_safe(product.barcode),
            _formula_safe(product.description),
            str(product.purchase_cost),
            str(product.selling_price),
            _formula_safe(product.supplier.name if product.supplier else ""),
            product.stock_quantity,
            product.minimum_stock,
        ])
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(
        stream,
        as_attachment=True,
        download_name="produkte.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@products_bp.route("/import/template.csv")
@login_required
def import_template_csv():
    require_permission("manage_products")
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Product name", "Category", "SKU", "Barcode", "Description",
        "Purchase cost", "Selling price", "Supplier", "Stock quantity", "Low-stock threshold",
    ])
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=produkt-import-template.csv"
    return response


@products_bp.route("/import", methods=["GET", "POST"])
@login_required
def import_products():
    require_permission("manage_products")
    business = current_business()
    if request.method == "GET":
        preview = session.get("product_import_preview")
        return render_template("products/import.html", preview=preview)

    if "confirm" in request.form:
        preview = session.pop("product_import_preview", None)
        if not preview:
            flash("Nuk ka parapamje importi për konfirmim.", "error")
            return redirect(url_for("products.import_products"))
        subscription = BusinessSubscription.query.filter_by(business_id=business.id).first()
        valid_rows = [row for row in preview if row["valid"]]
        enforce_quota(subscription, business.id, "product", increment=len(valid_rows))
        created = 0
        rejected = sum(1 for row in preview if not row["valid"])
        try:
            for row in valid_rows:
                category = None
                if row["category"]:
                    category = ProductCategory.query.filter_by(
                        business_id=business.id,
                        name=row["category"],
                        active=True,
                    ).first()
                    if category is None:
                        category = ProductCategory(business_id=business.id, name=row["category"])
                        db.session.add(category)
                        db.session.flush()
                supplier = None
                if row["supplier"]:
                    supplier = Supplier.query.filter_by(
                        business_id=business.id,
                        name=row["supplier"],
                        active=True,
                    ).first()
                    if supplier is None:
                        supplier = Supplier(business_id=business.id, name=row["supplier"])
                        db.session.add(supplier)
                        db.session.flush()
                product = Product(
                    business_id=business.id,
                    name=row["name"],
                    sku=row["sku"],
                    barcode=row["barcode"] or None,
                    description=row["description"] or None,
                    category_id=category.id if category else None,
                    supplier_id=supplier.id if supplier else None,
                    purchase_cost=Decimal(row["purchase_cost"]),
                    selling_price=Decimal(row["selling_price"]),
                    stock_quantity=0,
                    reserved_quantity=0,
                    minimum_stock=row["minimum_stock"],
                )
                db.session.add(product)
                db.session.flush()
                if row["stock_quantity"]:
                    inventory_adjust(
                        business.id, product.id, row["stock_quantity"], 0, current_user.id,
                        "stock_receipt", "Futje stoku nga importi",
                    )
                created += 1
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Importimi nuk u krye; asnjë rresht nuk u ndryshua.", "error")
            return redirect(url_for("products.import_products"))
        flash(f"Importi përfundoi: {created} të suksesshme, {rejected} të refuzuara.", "success")
        return redirect(url_for("products.index"))

    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Zgjidhni një skedar CSV ose XLSX.", "error")
        return redirect(url_for("products.import_products"))
    if os.path.splitext(uploaded.filename.lower())[1] not in {".csv", ".xlsx"}:
        flash("Formati i skedarit duhet të jetë CSV ose XLSX.", "error")
        return redirect(url_for("products.import_products"))
    if len(uploaded.read()) > 2 * 1024 * 1024:
        flash("Skedari tejkalon kufirin prej 2 MB.", "error")
        return redirect(url_for("products.import_products"))
    uploaded.seek(0)
    try:
        if uploaded.filename.lower().endswith(".csv"):
            text = uploaded.read().decode("utf-8-sig")
            reader = csv.DictReader(StringIO(text))
            rows = list(reader)
        else:
            workbook = load_workbook(BytesIO(uploaded.read()), read_only=True, data_only=True)
            sheet = workbook.active
            headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
            rows = [
                dict(zip(headers, [cell.value for cell in row]))
                for row in sheet.iter_rows(min_row=2)
            ]
    except Exception:
        flash("Skedari nuk mund të lexohet.", "error")
        return redirect(url_for("products.import_products"))
    if len(rows) > 5000:
        flash("Importi mund të përmbajë maksimumi 5000 rreshta.", "error")
        return redirect(url_for("products.import_products"))

    preview = []
    for index, source in enumerate(rows, start=2):
        name = str(source.get("Product name") or "").strip()
        sku = str(source.get("SKU") or "").strip()
        error = None
        text_values = (
            name,
            str(source.get("Category") or "").strip(),
            sku,
            str(source.get("Barcode") or "").strip(),
            str(source.get("Description") or "").strip(),
            str(source.get("Supplier") or "").strip(),
        )
        if any(value.startswith(("=", "+", "-", "@")) for value in text_values if value):
            error = "Teksti përmban karakter të pavlefshëm formule."
        try:
            purchase_cost = Decimal(str(source.get("Purchase cost") or "0"))
            selling_price = Decimal(str(source.get("Selling price") or "0"))
            stock_quantity = int(source.get("Stock quantity") or 0)
            minimum_stock = int(source.get("Low-stock threshold") or 5)
        except (InvalidOperation, ValueError):
            purchase_cost = Decimal("0")
            selling_price = Decimal("0")
            stock_quantity = 0
            minimum_stock = 5
            error = "Vlera numerike nuk është e vlefshme."
        if not name or not sku:
            error = "Emri dhe SKU janë të detyrueshëm."
        elif purchase_cost < 0 or selling_price < 0 or stock_quantity < 0 or minimum_stock < 0:
            error = "Çmimet dhe sasitë nuk mund të jenë negative."
        elif Product.query.filter_by(business_id=business.id, sku=sku).first():
            error = "SKU ekziston tashmë."
        preview.append({
            "row": index,
            "name": name,
            "category": str(source.get("Category") or "").strip(),
            "sku": sku,
            "barcode": str(source.get("Barcode") or "").strip(),
            "description": str(source.get("Description") or "").strip(),
            "purchase_cost": str(purchase_cost),
            "selling_price": str(selling_price),
            "supplier": str(source.get("Supplier") or "").strip(),
            "stock_quantity": stock_quantity,
            "minimum_stock": minimum_stock,
            "valid": error is None,
            "error": error,
        })
    session["product_import_preview"] = preview
    flash(f"Parapamja u krijua: {sum(row['valid'] for row in preview)} të vlefshme, {sum(not row['valid'] for row in preview)} të refuzuara.", "info")
    return redirect(url_for("products.import_products"))


@products_bp.route("/<int:product_id>/adjust", methods=["POST"])
@login_required
def adjust(product_id):
    require_permission("manage_inventory")
    business = current_business()
    product = db.session.get(Product, product_id)
    if not product or product.business_id != business.id:
        return "Jo i gjetur", 404
    try:
        change = int(request.form["change"])
    except (KeyError, ValueError):
        flash("Ndryshimi i stokut nuk është i vlefshëm.", "error")
        return redirect(url_for("products.index"))
    try:
        inventory_adjust(
            business.id, product.id, change, 0, current_user.id,
            "stock_receipt" if change >= 0 else "manual_stock_adjustment",
            request.form.get("reason", "stock_adjustment").strip() or "Rregullim manual stoku",
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("products.index"))
    db.session.commit()
    flash("Stoku u përditësua.", "success")
    return redirect(url_for("products.index"))
