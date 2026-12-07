from collections import defaultdict
from decimal import Decimal

from .models import (
    Courier,
    CourierSettlement,
    Customer,
    InventoryMovement,
    Order,
    Product,
    ProductVariant,
    ReturnRecord,
    Shipment,
)
from .financial.service import FinancialEngine


ZERO = Decimal("0").quantize(Decimal("0.01"))


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


class ReportingService:
    def __init__(self, business_id):
        self.business_id = business_id

    def delivered_orders(self, start=None, end=None):
        query = Order.query.filter(
            Order.business_id == self.business_id,
            Order.status == "delivered",
        )
        if start:
            query = query.filter(Order.created_at >= start)
        if end:
            query = query.filter(Order.created_at < end)
        return query.order_by(Order.created_at.asc()).all()

    def delivered_sales(self, start=None, end=None):
        """One row per delivered order in the period (newest first).

        Same population as sales_summary and FinancialEngine: delivered orders
        by creation time. Used by the sales CSV/XLSX/PDF exports.
        """
        rows = []
        for order in reversed(self.delivered_orders(start, end)):
            rows.append({
                "order_number": order.order_number,
                "created_at": order.created_at,
                "customer_name": order.customer.name,
                "city": order.customer.city,
                "source": order.source,
                "total": money(order.total),
                "discount": money(order.discount),
            })
        return rows

    def sales_summary(self, start=None, end=None):
        delivered = self.delivered_orders(start, end)
        all_orders = Order.query.filter(
            Order.business_id == self.business_id,
        )
        if start:
            all_orders = all_orders.filter(Order.created_at >= start)
        if end:
            all_orders = all_orders.filter(Order.created_at < end)
        all_orders = all_orders.all()
        gross_sales = ZERO
        discounts = ZERO
        refunded = ZERO
        for order in delivered:
            discounts += money(order.discount)
            gross_sales += sum(
                (money(item.unit_price_snapshot) * item.quantity for item in order.items),
                ZERO,
            )
        for order in delivered:
            for record in ReturnRecord.query.filter_by(
                business_id=self.business_id,
                order_id=order.id,
            ).all():
                if record.items:
                    refunded += sum(
                        (money(return_item.refund_amount) for return_item in record.items),
                        ZERO,
                    )
        net_sales = max(gross_sales - discounts - refunded, ZERO)
        average = (
            net_sales / len(delivered)
            if delivered else ZERO
        ).quantize(Decimal("0.01"))
        return {
            "gross_sales": gross_sales,
            "discounts": discounts,
            "refunds": refunded,
            "net_sales": net_sales,
            "completed_orders": len(delivered),
            "cancelled_orders": sum(order.status == "cancelled" for order in all_orders),
            "returned_orders": sum(order.status == "returned" for order in all_orders),
            "average_order_value": average,
        }

    def sales_by_source(self, start=None, end=None):
        rows = defaultdict(lambda: {
            "order_count": 0,
            "completed_sales": ZERO,
            "average_order_value": ZERO,
        })
        for order in self.delivered_orders(start, end):
            row = rows[order.source or "Tjetër"]
            row["order_count"] += 1
            row["completed_sales"] += money(order.total)
        for row in rows.values():
            row["average_order_value"] = (
                row["completed_sales"] / row["order_count"]
                if row["order_count"] else ZERO
            ).quantize(Decimal("0.01"))
        return dict(sorted(rows.items()))

    def sales_by_city(self, start=None, end=None):
        rows = defaultdict(lambda: {
            "order_count": 0,
            "completed_sales": ZERO,
            "average_order_value": ZERO,
            "returned_orders": 0,
        })
        for order in self.delivered_orders(start, end):
            city = order.customer.city or "Pa qytet"
            row = rows[city]
            row["order_count"] += 1
            row["completed_sales"] += money(order.total)
            row["returned_orders"] += sum(
                1 for record in ReturnRecord.query.filter_by(
                    business_id=self.business_id,
                    order_id=order.id,
                ).all()
            )
        for row in rows.values():
            row["average_order_value"] = (
                row["completed_sales"] / row["order_count"]
                if row["order_count"] else ZERO
            ).quantize(Decimal("0.01"))
        return dict(sorted(rows.items()))

    def product_performance(self, start=None, end=None):
        rows = {}
        for order in self.delivered_orders(start, end):
            for item in order.items:
                key = (item.product_id, item.variant_id)
                row = rows.setdefault(key, {
                    "product_name": item.product_name_snapshot or item.product.name,
                    "variant": item.variant_attributes_snapshot or "—",
                    "sku": item.sku_snapshot or item.product.sku,
                    "units_sold": 0,
                    "net_sales": ZERO,
                    "cogs": ZERO,
                    "returned_units": 0,
                })
                row["units_sold"] += item.quantity
                row["net_sales"] += money(item.unit_price_snapshot) * item.quantity
                row["cogs"] += money(item.unit_cost_snapshot) * item.quantity
        for order in self.delivered_orders(start, end):
            for record in ReturnRecord.query.filter_by(
                business_id=self.business_id,
                order_id=order.id,
            ).all():
                for return_item in record.items:
                    item = return_item.order_item
                    key = (item.product_id, item.variant_id)
                    if key in rows:
                        rows[key]["returned_units"] += return_item.quantity
                        rows[key]["cogs"] -= money(item.unit_cost_snapshot) * return_item.quantity
                        rows[key]["net_sales"] -= money(return_item.refund_amount)
        output = []
        for row in rows.values():
            gross_profit = row["net_sales"] - row["cogs"]
            return_rate = (
                Decimal(row["returned_units"]) / Decimal(row["units_sold"]) * Decimal("100")
                if row["units_sold"] else ZERO
            ).quantize(Decimal("0.01"))
            output.append({
                **row,
                "gross_profit": gross_profit,
                "return_rate": return_rate,
            })
        return sorted(output, key=lambda row: row["net_sales"], reverse=True)

    def customer_analytics(self, start=None, end=None):
        query = Order.query.filter(
            Order.business_id == self.business_id,
            Order.status == "delivered",
        )
        if start:
            query = query.filter(Order.created_at >= start)
        if end:
            query = query.filter(Order.created_at < end)
        orders = query.all()
        customers = defaultdict(lambda: {
            "customer_name": "",
            "phone": "",
            "city": "",
            "order_count": 0,
            "net_spend": ZERO,
        })
        for order in orders:
            row = customers[order.customer_id]
            row["customer_name"] = order.customer.name
            row["phone"] = order.customer.phone
            row["city"] = order.customer.city or ""
            row["order_count"] += 1
            row["net_spend"] += money(order.total)
        repeat_customers = sum(1 for row in customers.values() if row["order_count"] > 1)
        repeat_rate = (
            Decimal(repeat_customers) / Decimal(len(customers)) * Decimal("100")
            if customers else ZERO
        ).quantize(Decimal("0.01"))
        return {
            "customers": sorted(customers.values(), key=lambda row: row["net_spend"], reverse=True),
            "customer_count": len(customers),
            "repeat_customer_count": repeat_customers,
            "repeat_purchase_rate": repeat_rate,
        }

    def courier_performance(self, start=None, end=None):
        query = Shipment.query.filter(Shipment.business_id == self.business_id)
        if start:
            query = query.filter(Shipment.created_at >= start)
        if end:
            query = query.filter(Shipment.created_at < end)
        shipments = query.all()
        rows = {}
        for shipment in shipments:
            courier = shipment.courier
            row = rows.setdefault(courier.id, {
                "courier_name": courier.name,
                "shipment_count": 0,
                "delivered_count": 0,
                "returned_count": 0,
                "delivery_success_rate": ZERO,
            })
            row["shipment_count"] += 1
            if shipment.status == "delivered":
                row["delivered_count"] += 1
            if shipment.status == "returned" or shipment.order.status == "returned":
                row["returned_count"] += 1
        for row in rows.values():
            row["delivery_success_rate"] = (
                Decimal(row["delivered_count"]) / Decimal(row["shipment_count"]) * Decimal("100")
                if row["shipment_count"] else ZERO
            ).quantize(Decimal("0.01"))
        return sorted(rows.values(), key=lambda row: row["shipment_count"], reverse=True)

    def outstanding_cod_settlements(self, start=None, end=None):
        query = CourierSettlement.query.filter(
            CourierSettlement.business_id == self.business_id,
            CourierSettlement.discrepancy_amount > 0,
        )
        # Same period rule as FinancialEngine.outstanding_courier_payments:
        # the settlement's local calendar date.
        engine = FinancialEngine(self.business_id)
        if start:
            query = query.filter(CourierSettlement.settlement_date >= engine._local_date(start))
        if end:
            query = query.filter(CourierSettlement.settlement_date < engine._local_date(end))
        settlements = query.order_by(CourierSettlement.settlement_date.desc()).all()
        return [
            {
                "settlement_number": settlement.settlement_number,
                "courier_name": settlement.courier.name,
                "settlement_date": settlement.settlement_date,
                "outstanding": money(settlement.discrepancy_amount),
                "status": settlement.status,
            }
            for settlement in settlements
        ]

    def return_analytics(self, start=None, end=None):
        query = ReturnRecord.query.filter(ReturnRecord.business_id == self.business_id)
        if start:
            query = query.filter(ReturnRecord.created_at >= start)
        if end:
            query = query.filter(ReturnRecord.created_at < end)
        records = query.all()
        partial_count = 0
        damaged_count = 0
        refunded = ZERO
        partial_refunded = ZERO
        damaged_refunded = ZERO
        for record in records:
            if record.items:
                returned_quantity = sum(item.quantity for item in record.items)
                order_quantity = sum(item.quantity for item in record.order.items)
                if returned_quantity < order_quantity:
                    partial_count += 1
            if record.product_condition == "damaged":
                damaged_count += 1
            record_refunded = sum(
                (money(item.refund_amount) for item in record.items),
                ZERO,
            )
            refunded += record_refunded
            if record.items and sum(item.quantity for item in record.items) < sum(item.quantity for item in record.order.items):
                partial_refunded += record_refunded
            if record.product_condition == "damaged":
                damaged_refunded += record_refunded
        return {
            "return_count": len(records),
            "partial_return_count": partial_count,
            "damaged_return_count": damaged_count,
            "total_refunds": refunded,
            "partial_return_refunds": partial_refunded,
            "damaged_return_refunds": damaged_refunded,
        }

    def inventory_valuation(self):
        valuation = ZERO
        rows = []
        for product in Product.query.filter_by(business_id=self.business_id, active=True).all():
            variants = ProductVariant.query.filter_by(
                business_id=self.business_id,
                product_id=product.id,
                active=True,
            ).all()
            if variants:
                for variant in variants:
                    value = money(variant.purchase_cost) * variant.physical_stock
                    valuation += value
                    rows.append({
                        "product_name": product.name,
                        "sku": variant.sku or product.sku,
                        "variant": variant.attributes_json,
                        "physical_stock": variant.physical_stock,
                        "reserved_stock": variant.reserved_stock,
                        "purchase_cost": money(variant.purchase_cost),
                        "valuation": value,
                    })
            else:
                value = money(product.purchase_cost) * product.stock_quantity
                valuation += value
                rows.append({
                    "product_name": product.name,
                    "sku": product.sku,
                    "variant": "—",
                    "physical_stock": product.stock_quantity,
                    "reserved_stock": product.reserved_quantity,
                    "purchase_cost": money(product.purchase_cost),
                    "valuation": value,
                })
        return {"total_valuation": valuation, "items": sorted(rows, key=lambda row: row["valuation"], reverse=True)}

    def stock_movements(self, start=None, end=None):
        query = InventoryMovement.query.filter(InventoryMovement.business_id == self.business_id)
        if start:
            query = query.filter(InventoryMovement.created_at >= start)
        if end:
            query = query.filter(InventoryMovement.created_at < end)
        rows = []
        for movement in query.order_by(InventoryMovement.created_at.desc()).all():
            rows.append({
                "created_at": movement.created_at,
                "product_name": movement.product.name,
                "sku": movement.product.sku,
                "variant_id": movement.variant_id,
                "movement_type": movement.movement_type,
                "quantity_change": movement.quantity_change,
                "reason": movement.reason,
            })
        return rows

    def period_comparison(self, start, end):
        duration = end - start
        previous_end = start
        previous_start = start - duration
        current = self.sales_summary(start, end)
        previous = self.sales_summary(previous_start, previous_end)
        def change(current_value, previous_value):
            current_value = money(current_value)
            previous_value = money(previous_value)
            if previous_value == ZERO:
                return Decimal("100.00") if current_value else ZERO
            return ((current_value - previous_value) / previous_value * Decimal("100")).quantize(Decimal("0.01"))
        return {
            "current": current,
            "previous": previous,
            "net_sales_change_percent": change(current["net_sales"], previous["net_sales"]),
            "completed_orders_change_percent": change(current["completed_orders"], previous["completed_orders"]),
        }
