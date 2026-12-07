from decimal import Decimal
from sqlalchemy import func
from ..extensions import db
from ..models import (
    Order, OrderItem, Expense, ReturnRecord, ReturnItem,
    CourierSettlement, Shipment,
)

ZERO = Decimal("0").quantize(Decimal("0.01"))


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


class FinancialEngine:
    """
    Accounting rules:
    - Revenue is recognized only for delivered, non-cancelled orders.
    - Gross sales use historical unit prices; discounts are excluded separately.
    - COGS uses historical unit cost snapshots and excludes quantities covered by
      approved/processed full or partial return items.
    - Returned units with no explicit ReturnItem are treated as a legacy full
      return of the original order items.
    - Courier transfers are cash settlement events and never revenue.
    - Shipping/commission deductions reduce courier settlement balances, not sales.
    - Expense records are operating cash/expense events and are not also inferred
      from settlement deductions or shipment fees.
    """

    def __init__(self, business_id):
        self.business_id = business_id

    def _local_date(self, value):
        """Calendar date of a UTC-naive period bound in the business timezone.

        Expense and settlement dates are local calendar dates, while period
        bounds are UTC instants of local midnight (e.g. 1 June 00:00 Tirana is
        31 May 22:00 UTC). Comparing with value.date() would shift the period
        by one day.
        """
        from ..models import Business
        from ..timeutils import business_timezone, utc_naive_to_local
        zone = business_timezone(db.session.get(Business, self.business_id))
        return utc_naive_to_local(value, zone).date()

    def delivered_orders(self, start=None, end=None):
        query = Order.query.filter(
            Order.business_id == self.business_id,
            Order.status == "delivered",
        )
        if start:
            query = query.filter(Order.created_at >= start)
        if end:
            query = query.filter(Order.created_at < end)
        return query.all()

    def calculate(self, start=None, end=None):
        orders = self.delivered_orders(start, end)
        gross_sales = ZERO
        discounts = ZERO
        cogs = ZERO
        refunded = ZERO
        order_ids = [order.id for order in orders]

        for order in orders:
            discounts += money(order.discount)
            for item in order.items:
                gross_sales += money(item.unit_price_snapshot) * item.quantity
                cogs += money(item.unit_cost_snapshot) * item.quantity

        for order in orders:
            for record in ReturnRecord.query.filter_by(business_id=self.business_id, order_id=order.id).all():
                if record.items:
                    for return_item in record.items:
                        cogs -= money(return_item.order_item.unit_cost_snapshot) * return_item.quantity
                        refunded += money(return_item.refund_amount)
                else:
                    for item in order.items:
                        cogs -= money(item.unit_cost_snapshot) * item.quantity

        gross_sales = max(gross_sales, ZERO)
        cogs = max(cogs, ZERO)
        confirmed_revenue = max(gross_sales - discounts - refunded, ZERO)
        gross_profit = confirmed_revenue - cogs

        expense_query = Expense.query.filter(
            Expense.business_id == self.business_id,
            Expense.active.is_(True),
        )
        if start:
            expense_query = expense_query.filter(Expense.expense_date >= self._local_date(start))
        if end:
            expense_query = expense_query.filter(Expense.expense_date < self._local_date(end))
        expenses = expense_query.all()

        courier_expense_records = sum((money(e.amount) for e in expenses if e.category == "Shërbime korrieri"), ZERO)
        return_expense_records = sum((money(e.amount) for e in expenses if e.category == "Transporti i kthimeve"), ZERO)
        packaging_expenses = sum((money(e.amount) for e in expenses if e.category == "Ambalazhimi"), ZERO)
        marketing_expenses = sum((money(e.amount) for e in expenses if e.category == "Marketingu" or e.category == "Reklamimi"), ZERO)
        other_expenses = sum((money(e.amount) for e in expenses if e.category not in {
            "Shërbime korrieri", "Transporti i kthimeve", "Ambalazhimi", "Marketingu", "Reklamimi",
        }), ZERO)
        recorded_expenses = sum((money(e.amount) for e in expenses), ZERO)

        return_shipping = sum((money(r.shipping_expense) for r in ReturnRecord.query.filter_by(business_id=self.business_id).all()
                               if (not start or r.created_at >= start) and (not end or r.created_at < end)), ZERO)
        return_expenses = max(return_expense_records, return_shipping)

        settlement_query = CourierSettlement.query.filter_by(business_id=self.business_id)
        if start:
            settlement_query = settlement_query.filter(CourierSettlement.settlement_date >= self._local_date(start))
        if end:
            settlement_query = settlement_query.filter(CourierSettlement.settlement_date < self._local_date(end))
        settlements = settlement_query.all()
        commissions = sum((money(s.commission_amount) for s in settlements), ZERO)
        settlement_shipping = sum((money(s.shipping_deductions) for s in settlements), ZERO)
        courier_expenses = max(courier_expense_records, settlement_shipping)
        transferred = sum((money(s.transferred_amount) for s in settlements), ZERO)
        outstanding = sum((money(s.discrepancy_amount) for s in settlements if s.discrepancy_amount > 0), ZERO)

        operating_profit = gross_profit - courier_expenses - commissions - return_expenses - packaging_expenses - marketing_expenses - other_expenses
        margin = (operating_profit / confirmed_revenue * Decimal("100")).quantize(Decimal("0.01")) if confirmed_revenue else ZERO

        return {
            "gross_sales": gross_sales,
            "discounts": discounts,
            "refunds": refunded,
            "confirmed_revenue": confirmed_revenue,
            "cogs": cogs,
            "gross_profit": gross_profit,
            "courier_expenses": courier_expenses,
            "courier_commissions": commissions,
            "return_expenses": return_expenses,
            "packaging_expenses": packaging_expenses,
            "marketing_expenses": marketing_expenses,
            "other_expenses": other_expenses,
            "recorded_expenses": recorded_expenses,
            "estimated_operating_profit": operating_profit,
            "profit_margin": margin,
            "outstanding_courier_payments": outstanding,
            "funds_received": transferred,
        }

    def product_profitability(self):
        results = {}
        for order in self.delivered_orders():
            for item in order.items:
                row = results.setdefault(item.product_id, {
                    "product": item.product,
                    "units_sold": 0,
                    "units_returned": 0,
                    "sales_revenue": ZERO,
                    "cogs": ZERO,
                    "discounts": ZERO,
                    "shipping_cost": ZERO,
                    "return_cost": ZERO,
                })
                row["units_sold"] += item.quantity
                row["sales_revenue"] += money(item.unit_price_snapshot) * item.quantity
                row["cogs"] += money(item.unit_cost_snapshot) * item.quantity

        for return_record in ReturnRecord.query.filter_by(business_id=self.business_id).all():
            if return_record.items:
                for return_item in return_record.items:
                    item = return_item.order_item
                    row = results.get(item.product_id)
                    if row:
                        row["units_returned"] += return_item.quantity
                        row["cogs"] -= money(item.unit_cost_snapshot) * return_item.restocked_quantity
                        row["return_cost"] += money(return_record.shipping_expense)
            else:
                for item in return_record.order.items:
                    row = results.get(item.product_id)
                    if row:
                        row["units_returned"] += item.quantity
                        row["cogs"] -= money(item.unit_cost_snapshot) * item.quantity
                        row["return_cost"] += money(return_record.shipping_expense)

        output = []
        for row in results.values():
            gross_profit = row["sales_revenue"] - row["cogs"]
            margin = gross_profit / row["sales_revenue"] * Decimal("100") if row["sales_revenue"] else ZERO
            output.append({
                **row,
                "gross_profit": gross_profit,
                "profit_margin": margin.quantize(Decimal("0.01")),
                "return_rate": (Decimal(row["units_returned"]) / Decimal(row["units_sold"]) * Decimal("100")).quantize(Decimal("0.01")) if row["units_sold"] else ZERO,
            })
        return output
