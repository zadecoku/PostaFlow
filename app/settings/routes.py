from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zoneinfo import available_timezones

from email_validator import EmailNotValidError, validate_email
from PIL import Image, UnidentifiedImageError
from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory,
    session, url_for,
)
from flask_login import current_user, login_required, logout_user
from sqlalchemy.exc import SQLAlchemyError

from ..extensions import db
from ..models import (
    BusinessSettings, Courier, CourierSettlement, Expense, Order, ReturnRecord, User,
)
from ..tenant import current_business, require_permission


from ..security import bump_session_version, rate_limited, secure_password

settings_bp = Blueprint("settings", __name__, url_prefix="/settings")
ALLOWED_CURRENCIES = {"ALL", "EUR", "USD"}
IMAGE_FORMATS = {
    ".png": ("PNG", ".png"),
    ".jpg": ("JPEG", ".jpg"),
    ".jpeg": ("JPEG", ".jpg"),
    ".webp": ("WEBP", ".webp"),
}
MAX_LOGO_SIZE = 2 * 1024 * 1024


def _read_business_logo(file, business_id):
    if not file or not file.filename:
        return None
    suffix = Path(file.filename).suffix.lower()
    if suffix not in IMAGE_FORMATS:
        raise ValueError("Logo duhet të jetë PNG, JPG ose WEBP.")
    expected_format, stored_suffix = IMAGE_FORMATS[suffix]
    file.stream.seek(0, 2)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > MAX_LOGO_SIZE:
        raise ValueError("Logo nuk mund të kalojë 2 MB.")
    try:
        image = Image.open(file.stream)
        if image.format != expected_format or image.width * image.height > 16_000_000:
            raise ValueError("Skedari i logos nuk është imazh i vlefshëm ose ka përmasa tepër të mëdha.")
        image.load()
        output = BytesIO()
        if image.format == "JPEG":
            image.convert("RGB").save(output, format="JPEG", quality=90, optimize=True)
        else:
            image.save(output, format=image.format)
        image.close()
        output.seek(0)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Skedari i logos nuk mund të dekodohet si imazh i vlefshëm.") from exc

    relative_folder = Path("uploads") / str(business_id) / "logos"
    folder = Path(current_app.instance_path) / relative_folder
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{stored_suffix}"
    (folder / stored_name).write_bytes(output.getvalue())
    return (relative_folder / stored_name).as_posix(), folder / stored_name


@settings_bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    business = current_business()
    require_permission("manage_settings")
    settings = BusinessSettings.query.filter_by(business_id=business.id).first()
    if settings is None:
        settings = BusinessSettings(business_id=business.id, timezone="Europe/Tirane")
        db.session.add(settings)
        db.session.flush()
    couriers = Courier.query.filter_by(
        business_id=business.id,
        active=True,
    ).order_by(Courier.name).all()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip() or None
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip() or None
        category = request.form.get("category", "").strip()
        currency = request.form.get("currency", "").strip().upper()
        timezone_name = request.form.get("timezone", "").strip()
        courier_id_text = request.form.get("default_courier_id", "").strip()

        if not name or len(name) > 160 or len(category) > 80:
            flash("Emri i biznesit është i detyrueshëm dhe kategoria duhet të jetë e vlefshme.", "error")
            return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)
        if phone and len(phone) > 32 or address and len(address) > 255:
            flash("Telefoni ose adresa tejkalon gjatësinë e lejuar.", "error")
            return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)
        if currency not in ALLOWED_CURRENCIES or timezone_name not in available_timezones():
            flash("Monedha ose zona kohore nuk mbështetet.", "error")
            return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)
        if currency != business.currency:
            has_financial_activity = any((
                Order.query.filter_by(business_id=business.id).first(),
                Expense.query.filter_by(business_id=business.id).first(),
                CourierSettlement.query.filter_by(business_id=business.id).first(),
                ReturnRecord.query.filter_by(business_id=business.id).first(),
            ))
            if has_financial_activity:
                flash("Monedha nuk mund të ndryshohet pasi janë regjistruar transaksione financiare.", "error")
                return render_template(
                    "settings/index.html",
                    business=business,
                    settings=settings,
                    couriers=couriers,
                )
        if email:
            try:
                email = validate_email(email, check_deliverability=False).normalized
            except EmailNotValidError:
                flash("Email-i i kontaktit nuk është i vlefshëm.", "error")
                return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)
            if len(email) > 255:
                flash("Email-i i kontaktit është tepër i gjatë.", "error")
                return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)

        courier = None
        if courier_id_text:
            if not courier_id_text.isascii() or not courier_id_text.isdecimal():
                abort(400)
            courier = Courier.query.filter_by(
                id=int(courier_id_text),
                business_id=business.id,
                active=True,
            ).first()
            if courier is None:
                abort(400)

        uploaded = None
        try:
            uploaded = _read_business_logo(request.files.get("logo"), business.id)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)

        business.name = name
        business.phone = phone
        business.category = category or "Tjetër"
        business.currency = currency
        settings.address = address
        settings.contact_email = email or None
        settings.timezone = timezone_name
        settings.default_courier_id = courier.id if courier else None
        if uploaded:
            settings.logo_path = uploaded[0]
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            if uploaded and uploaded[1].is_file():
                uploaded[1].unlink()
            raise
        flash("Cilësimet e biznesit u ruajtën.", "success")
        return redirect(url_for("settings.index"))

    return render_template("settings/index.html", business=business, settings=settings, couriers=couriers)


@settings_bp.route("/logo")
@login_required
def logo():
    business = current_business()
    require_permission("view_dashboard")
    settings = BusinessSettings.query.filter_by(business_id=business.id).first()
    if not settings or not settings.logo_path:
        abort(404)
    return send_from_directory(
        current_app.instance_path,
        settings.logo_path,
        as_attachment=False,
    )


@settings_bp.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    user = User.query.filter_by(id=current_user.id, active=True).first()
    if user is None:
        abort(403)
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirmation", "")
        if rate_limited("password-change", 5, 900, identity=f"user:{user.id}"):
            flash("Shumë përpjekje për ndryshimin e fjalëkalimit. Provoni përsëri më vonë.", "error")
            return render_template("settings/password.html"), 429
        if not user.check_password(current_password):
            flash("Fjalëkalimi aktual nuk është i saktë.", "error")
            return render_template("settings/password.html")
        if not secure_password(new_password, min_length=12) or new_password != confirmation:
            flash("Fjalëkalimi i ri duhet të ketë të paktën 12 karaktere, një shkronjë dhe një numër, dhe konfirmimet të përputhen.", "error")
            return render_template("settings/password.html")
        user.set_password(new_password)
        bump_session_version(user)
        db.session.commit()
        logout_user()
        session.clear()
        flash("Fjalëkalimi u ndryshua. Hyni përsëri me kredencialet e reja.", "success")
        return redirect(url_for("auth.login"))
    return render_template("settings/password.html")
