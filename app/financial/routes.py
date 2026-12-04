from datetime import datetime, timedelta
from decimal import Decimal
from flask import Blueprint, render_template, request, abort
from flask_login import login_required
from ..tenant import current_business, require_permission
from ..models import Expense, CourierSettlement, ReturnRecord, ReturnItem, Order, Shipment
from ..extensions import db
from ..timeutils import business_timezone, local_midnight_to_utc_naive, utc_naive_to_local
from .service import FinancialEngine, money

financial_bp = Blueprint("financial", __name__, url_prefix="/financial")


def period_bounds(business):
    start_text = request.args.get("start", "").strip()
    end_text = request.args.get("end", "").strip()
    zone = business_timezone(business)
    today = datetime.now(zone).date()
    if start_text:
        try:
            start_date = datetime.strptime(start_text, "%Y-%m-%d").date()
        except ValueError:
            abort(400)
    else:
        start_date = today.replace(day=1)
    if end_text:
        try:
            end_date = datetime.strptime(end_text, "%Y-%m-%d").date() + timedelta(days=1)
        except ValueError:
            abort(400)
    else:
        end_date = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    if end_date <= start_date:
        abort(400)
    return (
        local_midnight_to_utc_naive(start_date, zone),
        local_midnight_to_utc_naive(end_date, zone),
        start_date,
        end_date,
        zone,
    )


@financial_bp.route("/")
@login_required
def overview():
    require_permission("view_financial_reports")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    metrics = FinancialEngine(business.id).calculate(start, end)

    monthly_labels = []
    monthly_revenue = []
    monthly_expenses = []
    monthly_profit = []
    cursor = utc_naive_to_local(start, zone).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(12):
        if cursor.month == 12:
            next_month = cursor.replace(year=cursor.year + 1, month=1)
        else:
            next_month = cursor.replace(month=cursor.month + 1)
        month_metrics = FinancialEngine(business.id).calculate(
            local_midnight_to_utc_naive(cursor.date(), zone),
            local_midnight_to_utc_naive(next_month.date(), zone),
        )
        monthly_labels.append(cursor.strftime("%m/%Y"))
        monthly_revenue.append(float(month_metrics["confirmed_revenue"]))
        monthly_expenses.append(float(month_metrics["recorded_expenses"]))
        monthly_profit.append(float(month_metrics["estimated_operating_profit"]))
        cursor = next_month

    category_rows = db.session.query(Expense.category, db.func.sum(Expense.amount)).filter(
        Expense.business_id == business.id,
        Expense.active.is_(True),
        Expense.expense_date >= start_date,
        Expense.expense_date < end_date,
    ).group_by(Expense.category).all()
    return render_template(
        "financial/overview.html",
        metrics=metrics,
        start=start,
        end=end,
        end_display=(end_date - timedelta(days=1)).strftime("%Y-%m-%d"),
        chart_data={
            "labels": monthly_labels,
            "revenue": monthly_revenue,
            "expenses": monthly_expenses,
            "profit": monthly_profit,
            "expenseCategories": [row[0] for row in category_rows],
            "expenseValues": [float(row[1] or 0) for row in category_rows],
        },
    )


@financial_bp.route("/profitability")
@login_required
def profitability():
    require_permission("view_financial_reports")
    business = current_business()
    sort = request.args.get("sort", "revenue")
    rows = FinancialEngine(business.id).product_profitability()
    sorters = {
        "revenue": lambda row: row["sales_revenue"],
        "profit": lambda row: row["gross_profit"],
        "volume": lambda row: row["units_sold"],
        "returns": lambda row: row["return_rate"],
    }
    rows.sort(key=sorters.get(sort, sorters["revenue"]), reverse=True)
    return render_template("financial/profitability.html", rows=rows, sort=sort)


@financial_bp.route("/cash-flow")
@login_required
def cash_flow():
    require_permission("view_financial_reports")
    business = current_business()
    start, end, start_date, end_date, _zone = period_bounds(business)
    settlements = CourierSettlement.query.filter(
        CourierSettlement.business_id == business.id,
        CourierSettlement.settlement_date >= start_date,
        CourierSettlement.settlement_date < end_date,
    ).all()
    expense_payments = sum((money(e.amount) for e in Expense.query.filter(
        Expense.business_id == business.id,
        Expense.active.is_(True),
        Expense.expense_date >= start_date,
        Expense.expense_date < end_date,
    ).all()), Decimal("0"))
    courier_received = sum((money(s.transferred_amount) for s in settlements), Decimal("0"))
    outstanding = sum((money(s.discrepancy_amount) for s in settlements if s.discrepancy_amount > 0), Decimal("0"))
    refund_paid = sum((money(r.refund_amount) for r in ReturnItem.query.join(ReturnRecord).filter(
        ReturnRecord.business_id == business.id,
        ReturnRecord.created_at >= start,
        ReturnRecord.created_at < end,
        ReturnRecord.refund_status == "processed",
    ).all()), Decimal("0"))
    settlement_order_ids = {
        item.order_id for settlement in settlements
        for item in settlement.items
    }
    direct_orders = Order.query.filter(
        Order.business_id == business.id,
        Order.status == "delivered",
        Order.payment_status == "collected",
        Order.created_at >= start,
        Order.created_at < end,
        ~Order.id.in_(settlement_order_ids) if settlement_order_ids else True,
    ).all()
    shipped_order_ids = {row[0] for row in db.session.query(Shipment.order_id).filter(Shipment.business_id == business.id).all()}
    direct_received = sum((money(o.total) for o in direct_orders if o.id not in shipped_order_ids), Decimal("0"))
    net_movement = direct_received + courier_received - expense_payments - refund_paid
    return render_template(
        "financial/cash_flow.html",
        direct_received=direct_received,
        courier_received=courier_received,
        outstanding=outstanding,
        expense_payments=expense_payments,
        refund_payments=refund_paid,
        net_movement=net_movement,
        start=start,
        end=end,
        end_display=(end_date - timedelta(days=1)).strftime("%Y-%m-%d"),
    )
