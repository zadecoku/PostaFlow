from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import Blueprint, g, render_template, request
from flask_login import login_required
from sqlalchemy import func
from ..extensions import db
from ..models import Order, Shipment, CourierSettlement, Courier, ReturnRecord
from ..tenant import current_business, require_permission
from ..financial.service import FinancialEngine
from ..timeutils import business_timezone
from ..notification_service import maybe_scan
from ..onboarding_service import checklist
from ..inventory_service import low_stock_items

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")


@dashboard_bp.route("/")
@login_required
def index():
    require_permission("view_dashboard")
    business = current_business()
    maybe_scan(business)
    business_zone = business_timezone(business)
    local_now = datetime.now(business_zone)
    today_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = today_local.astimezone(timezone.utc).replace(tzinfo=None)
    start_month = today_local.replace(day=1).astimezone(timezone.utc).replace(tzinfo=None)
    previous_month_local = today_local.replace(day=1) - timedelta(days=1)
    previous_month_start_local = previous_month_local.replace(day=1)
    previous_month_days = (today_local.replace(day=1) - previous_month_start_local).days
    comparable_days = min(today_local.day, previous_month_days)
    previous_period_end_local = previous_month_start_local + timedelta(days=comparable_days)
    previous_month_start = previous_month_start_local.astimezone(timezone.utc).replace(tzinfo=None)
    previous_period_end = previous_period_end_local.astimezone(timezone.utc).replace(tzinfo=None)
    yesterday = (today_local - timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
    selected_range = request.args.get("range", "14")
    if selected_range == "month":
        chart_start_local = today_local.replace(day=1)
        chart_range_label = "Që nga fillimi i muajit"
    else:
        days = int(selected_range) if selected_range in {"7", "14", "30"} else 14
        selected_range = str(days)
        chart_start_local = today_local - timedelta(days=days - 1)
        chart_range_label = f"{days} ditët e fundit"
    chart_start = chart_start_local.astimezone(timezone.utc).replace(tzinfo=None)
    base = Order.query.filter_by(business_id=business.id)
    total_orders = base.count()
    today_orders = base.filter(Order.created_at >= today).count()
    yesterday_orders = base.filter(Order.created_at >= yesterday, Order.created_at < today).count()
    month_orders = base.filter(Order.created_at >= start_month).count()
    confirmed_total_query = db.session.query(func.coalesce(func.sum(Order.total), 0)).filter(
        Order.business_id == business.id,
        Order.status == "delivered",
        Order.created_at >= start_month,
    )
    confirmed_total = confirmed_total_query.scalar() or Decimal("0")
    previous_revenue = db.session.query(func.coalesce(func.sum(Order.total), 0)).filter(
        Order.business_id == business.id,
        Order.status == "delivered",
        Order.created_at >= previous_month_start,
        Order.created_at < previous_period_end,
    ).scalar() or Decimal("0")
    pending = base.filter(Order.status.in_(["new", "confirmed", "preparing", "ready", "shipped"])).count()
    returned = base.filter_by(status="returned").filter(Order.created_at >= start_month).count()
    previous_returned = base.filter_by(status="returned").filter(
        Order.created_at >= previous_month_start, Order.created_at < previous_period_end
    ).count()
    delivered = base.filter_by(status="delivered").filter(Order.created_at >= start_month).count()
    previous_delivered = base.filter_by(status="delivered").filter(
        Order.created_at >= previous_month_start, Order.created_at < previous_period_end
    ).count()
    # Same rule as the products page and notifications: available stock
    # (physical - reserved) per active variant, counted per product.
    low_stock = len({item["product"].id for item in low_stock_items(business.id)})
    recent = base.order_by(Order.created_at.desc()).limit(8).all()

    chart_days = (today_local.date() - chart_start_local.date()).days + 1
    orders_by_day = {(chart_start_local + timedelta(days=offset)).date().isoformat(): 0 for offset in range(chart_days)}
    revenue_by_day = {day: Decimal("0") for day in orders_by_day}
    chart_orders = base.filter(Order.created_at >= chart_start).all()
    for order in chart_orders:
        created_at = order.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        day = created_at.astimezone(business_zone).date().isoformat()
        if day in orders_by_day:
            orders_by_day[day] += 1
            if order.status == "delivered":
                revenue_by_day[day] += order.total

    statuses = db.session.query(Order.status, func.count(Order.id)).filter(
        Order.business_id == business.id
    ).group_by(Order.status).all()
    status_labels = {
        "new": "Të reja", "confirmed": "Konfirmuara", "preparing": "Në përgatitje",
        "ready": "Gati për dërgesë", "shipped": "Dërguara", "delivered": "Dorëzuara",
        "returned": "Të kthyera", "cancelled": "Anuluara",
    }

    def period_comparison(current, previous, period_label):
        if previous <= 0:
            return None
        difference = current - previous
        percent_change = (Decimal(str(difference)) / Decimal(str(previous))) * 100
        if difference == 0:
            label = f"Pa ndryshim {period_label}"
        else:
            sign = "+" if difference > 0 else "−"
            label = f"{sign}{abs(percent_change):.0f}% {period_label}"
        return {"direction": "up" if difference > 0 else "down" if difference < 0 else "same", "label": label}

    month_compare_label = "kundrejt së njëjtës periudhë muajin e kaluar"
    kpis = [
        ("Gjithsej porosi", total_orders, "shopping-bag", "count", None),
        ("Porosi sot", today_orders, "calendar-days", "count", period_comparison(today_orders, yesterday_orders, "kundrejt ditës së djeshme")),
        ("Të ardhura këtë muaj", confirmed_total, "circle-dollar-sign", "money", period_comparison(confirmed_total, previous_revenue, month_compare_label)),
        ("Porosi të dorëzuara këtë muaj", delivered, "package-check", "count", period_comparison(delivered, previous_delivered, month_compare_label)),
        ("Dërgesa në pritje", pending, "truck", "count", None),
        ("Porosi të kthyera këtë muaj", returned, "rotate-ccw", "count", period_comparison(returned, previous_returned, month_compare_label)),
        ("Produkte me stok të ulët", low_stock, "triangle-alert", "count", None),
    ]
    pending_shipments = Shipment.query.filter(
        Shipment.business_id == business.id,
        Shipment.status.in_(["pending", "handed_to_courier", "in_transit"]),
    ).count()
    delivered_shipments = Shipment.query.filter_by(business_id=business.id, status="delivered").count()
    returned_shipments = Shipment.query.filter_by(business_id=business.id, status="returned").count()
    outstanding = db.session.query(func.coalesce(func.sum(CourierSettlement.discrepancy_amount), 0)).filter(
        CourierSettlement.business_id == business.id,
        CourierSettlement.status == "partial",
        CourierSettlement.discrepancy_amount > 0,
    ).scalar() or Decimal("0")
    settled = db.session.query(func.coalesce(func.sum(CourierSettlement.transferred_amount), 0)).filter(
        CourierSettlement.business_id == business.id,
        CourierSettlement.status == "settled",
    ).scalar() or Decimal("0")
    total_shipments = Shipment.query.filter_by(business_id=business.id).count()
    return_rate = (Decimal(returned_shipments) / Decimal(total_shipments) * 100).quantize(Decimal("1")) if total_shipments else Decimal("0")
    financial = FinancialEngine(business.id).calculate(
        start_month,
        local_now.astimezone(timezone.utc).replace(tzinfo=None),
    )
    kpis.extend([
        ("Fitimi operativ i vlerësuar", financial["estimated_operating_profit"], "wallet-cards", "money", None),
        ("Shpenzime këtë muaj", financial["recorded_expenses"], "receipt-text", "money", None),
        ("Të ardhura të konfirmuara", financial["confirmed_revenue"], "badge-check", "money", None),
        ("Borxh i korrierëve", financial["outstanding_courier_payments"], "truck", "money", None),
    ])
    courier_performance = []
    for courier in Courier.query.filter_by(business_id=business.id, active=True).all():
        courier_total = Shipment.query.filter_by(business_id=business.id, courier_id=courier.id).count()
        courier_delivered = Shipment.query.filter_by(
            business_id=business.id, courier_id=courier.id, status="delivered"
        ).count()
        courier_performance.append({
            "name": courier.name,
            "delivered": courier_delivered,
            "total": courier_total,
            "rate": (Decimal(courier_delivered) / Decimal(courier_total) * 100).quantize(Decimal("1")) if courier_total else Decimal("0"),
        })
    chart_data = {
        "labels": [datetime.fromisoformat(day).strftime("%d/%m") for day in orders_by_day],
        "orders": list(orders_by_day.values()),
        "revenue": [float(value) for value in revenue_by_day.values()],
        "statusLabels": [status_labels.get(status, status) for status, _ in statuses],
        "statusValues": [count for _, count in statuses],
    }
    weekday_names = {
        "Monday": "E hënë", "Tuesday": "E martë", "Wednesday": "E mërkurë",
        "Thursday": "E enjte", "Friday": "E premte", "Saturday": "E shtunë",
        "Sunday": "E diel",
    }
    return render_template(
        "dashboard/index.html",
        onboarding=checklist(business, g.membership),
        kpis=kpis,
        recent=recent,
        chart_data=chart_data,
        business=business,
        today_label=f"{weekday_names[local_now.strftime('%A')]}, {local_now.strftime('%d/%m/%Y')}",
        month_orders=month_orders,
        selected_range=selected_range,
        chart_range_label=chart_range_label,
        courier_performance=courier_performance,
    )
