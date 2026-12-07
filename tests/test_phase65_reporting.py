"""Phase 6.5: financial/reporting reliability on a controlled synthetic dataset.

Expected values are computed by hand below (not by the code under test).
Business timezone: Europe/Tirane (UTC+2 in June). Period: 1–30 June 2026,
i.e. UTC [2026-05-31 22:00, 2026-06-30 22:00).

Delivered orders inside the period
  O1  2026-06-05  P1 x3 @10.00 (cost 4.00), discount 2.00
  O2  2026-06-10  P2 x2 @20.00 (cost 7.50); 1 unit returned, refund 20.00;
                  P2's cost is later raised to 9.00 (the snapshot must win)
  O4  2026-05-31 22:30 UTC = 1 June 00:30 local; P1 x1 @10.00 (cost 4.00)
Excluded: O3 cancelled, O5 at 31 May 23:30 local, O6 returned (not delivered).

  gross sales   = 30 + 40 + 10                = 80.00
  discounts     =                                2.00
  refunds       =                               20.00
  revenue       = 80 - 2 - 20                  = 58.00
  COGS          = 12 + 15 + 4 - 7.50 (return)  = 23.50
  gross profit  = 58 - 23.50                   = 34.50
Expenses (local calendar dates): 31 May rent 100 (excluded), 1 June marketing
5.00, 30 June packaging 3.00 -> recorded 8.00.
Return shipping 2.00. Settlements on 20 June (commission 1.00, shipping 1.50,
collected 68, transferred 60 -> discrepancy +5.50) and 21 June (collected 10,
transferred 13 -> discrepancy -3.00, not outstanding).
  operating profit = 34.50 - 1.50 - 1.00 - 2.00 - 3.00 - 5.00 = 22.00
  margin           = 22 / 58 * 100 = 37.93 %
"""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

from openpyxl import load_workbook

from app.extensions import db
from app.financial.service import FinancialEngine
from app.models import (
    Business, Courier, CourierSettlement, Customer, Expense, Order, OrderItem, Product,
    ReturnItem, ReturnRecord, Shipment,
)
from app.reporting_service import ReportingService

from test_app import app, client, login  # noqa: F401  (fixtures)

PERIOD = {"start": "2026-06-01", "end": "2026-06-30"}
START_UTC = datetime(2026, 5, 31, 22, 0)
END_UTC = datetime(2026, 6, 30, 22, 0)

EXPECTED = {
    "gross_sales": Decimal("80.00"),
    "discounts": Decimal("2.00"),
    "refunds": Decimal("20.00"),
    "confirmed_revenue": Decimal("58.00"),
    "cogs": Decimal("23.50"),
    "gross_profit": Decimal("34.50"),
    "courier_expenses": Decimal("1.50"),
    "courier_commissions": Decimal("1.00"),
    "return_expenses": Decimal("2.00"),
    "packaging_expenses": Decimal("3.00"),
    "marketing_expenses": Decimal("5.00"),
    "other_expenses": Decimal("0.00"),
    "recorded_expenses": Decimal("8.00"),
    "estimated_operating_profit": Decimal("22.00"),
    "profit_margin": Decimal("37.93"),
    "outstanding_courier_payments": Decimal("5.50"),
    "funds_received": Decimal("73.00"),
}


def build_dataset(app):
    with app.app_context():
        business = Business.query.filter_by(name="Test 1").one()
        bid = business.id
        customer = Customer(business_id=bid, name="Klient Raporti", phone="+355691111111",
                            city="Tiranë", address="Rruga 1")
        p1 = Product(business_id=bid, name="Produkt 1", sku="R-P1", purchase_cost=Decimal("4.00"),
                     selling_price=Decimal("10.00"), stock_quantity=100)
        p2 = Product(business_id=bid, name="Produkt 2", sku="R-P2", purchase_cost=Decimal("7.50"),
                     selling_price=Decimal("20.00"), stock_quantity=100)
        courier = Courier(business_id=bid, name="Korrier Raporti")
        db.session.add_all([customer, p1, p2, courier])
        db.session.flush()

        def order(number, status, created_at, product, quantity, discount="0.00"):
            unit = Decimal(product.selling_price)
            record = Order(business_id=bid, customer_id=customer.id, order_number=number, status=status,
                           created_at=created_at, discount=Decimal(discount),
                           total=unit * quantity - Decimal(discount), source="Instagram")
            db.session.add(record)
            db.session.flush()
            db.session.add(OrderItem(order_id=record.id, product_id=product.id, quantity=quantity,
                                     unit_price_snapshot=unit, unit_cost_snapshot=Decimal(product.purchase_cost),
                                     product_name_snapshot=product.name, sku_snapshot=product.sku))
            db.session.flush()
            return record

        order("R-O1", "delivered", datetime(2026, 6, 5, 10, 0), p1, 3, "2.00")
        o2 = order("R-O2", "delivered", datetime(2026, 6, 10, 9, 0), p2, 2)
        order("R-O3", "cancelled", datetime(2026, 6, 12, 9, 0), p1, 5)
        order("R-O4", "delivered", datetime(2026, 5, 31, 22, 30), p1, 1)
        order("R-O5", "delivered", datetime(2026, 5, 31, 21, 30), p1, 2)
        order("R-O6", "returned", datetime(2026, 6, 15, 9, 0), p2, 1)

        shipment = Shipment(business_id=bid, order_id=o2.id, courier_id=courier.id,
                            tracking_number="R-TRK-2", status="delivered")
        db.session.add(shipment)
        db.session.flush()
        record = ReturnRecord(business_id=bid, shipment_id=shipment.id, order_id=o2.id, reason="Masa",
                              shipping_expense=Decimal("2.00"), created_at=datetime(2026, 6, 11, 9, 0))
        db.session.add(record)
        db.session.flush()
        db.session.add(ReturnItem(return_record_id=record.id, order_item_id=o2.items[0].id, quantity=1,
                                  refund_amount=Decimal("20.00")))
        p2.purchase_cost = Decimal("9.00")  # after the sale: historical cost must not change

        for day, category, amount in ((date(2026, 5, 31), "Qiraja", "100.00"),
                                      (date(2026, 6, 1), "Marketingu", "5.00"),
                                      (date(2026, 6, 30), "Ambalazhimi", "3.00")):
            db.session.add(Expense(business_id=bid, description=category, category=category,
                                   amount=Decimal(amount), currency="ALL", expense_date=day,
                                   payment_method="Kartë"))
        db.session.add_all([
            CourierSettlement(business_id=bid, courier_id=courier.id, settlement_number="R-S1",
                              settlement_date=date(2026, 6, 20), collected_amount=Decimal("68.00"),
                              transferred_amount=Decimal("60.00"), commission_amount=Decimal("1.00"),
                              shipping_deductions=Decimal("1.50"), discrepancy_amount=Decimal("5.50"),
                              status="partial"),
            CourierSettlement(business_id=bid, courier_id=courier.id, settlement_number="R-S2",
                              settlement_date=date(2026, 6, 21), collected_amount=Decimal("10.00"),
                              transferred_amount=Decimal("13.00"), discrepancy_amount=Decimal("-3.00"),
                              status="partial"),
        ])
        db.session.commit()
        return bid


def html_money(value):
    """The app's `money` filter: 1.234,50 lekë (",00" dropped)."""
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return (text[:-3] if text.endswith(",00") else text) + " lekë"


def test_engine_matches_hand_computed_values(app):
    bid = build_dataset(app)
    with app.app_context():
        metrics = FinancialEngine(bid).calculate(START_UTC, END_UTC)
        for key, expected in EXPECTED.items():
            assert metrics[key] == expected, (key, metrics[key], expected)
            assert isinstance(metrics[key], Decimal), key
        summary = ReportingService(bid).sales_summary(START_UTC, END_UTC)
        assert summary["gross_sales"] == EXPECTED["gross_sales"]
        assert summary["net_sales"] == EXPECTED["confirmed_revenue"]
        assert summary["completed_orders"] == 3
        assert summary["cancelled_orders"] == 1 and summary["returned_orders"] == 1
        sales = ReportingService(bid).delivered_sales(START_UTC, END_UTC)
        assert [row["order_number"] for row in sales] == ["R-O2", "R-O1", "R-O4"]


def test_html_csv_and_xlsx_financial_figures_agree(client, app):
    build_dataset(app)
    login(client)
    overview = client.get("/financial/", query_string=PERIOD).get_data(as_text=True)
    for key in ("confirmed_revenue", "gross_profit", "recorded_expenses",
                "estimated_operating_profit", "outstanding_courier_payments", "funds_received",
                "return_expenses"):
        assert html_money(EXPECTED[key]) in overview, (key, html_money(EXPECTED[key]))
    assert "37.93%" in overview

    center = client.get("/reports/", query_string=PERIOD).get_data(as_text=True)
    assert html_money(EXPECTED["confirmed_revenue"]) in center

    csv_rows = list(csv.reader(io.StringIO(
        client.get("/reports/financial.csv", query_string=PERIOD).get_data(as_text=True))))
    csv_values = {row[0]: row[1] for row in csv_rows if len(row) == 2}
    workbook = load_workbook(io.BytesIO(client.get("/reports/financial.xlsx", query_string=PERIOD).data))
    xlsx_values = {row[0]: row[1] for row in workbook.active.iter_rows(values_only=True) if row[0]}
    for key, expected in EXPECTED.items():
        assert Decimal(csv_values[key]) == expected, ("csv", key)
        assert Decimal(str(xlsx_values[key])) == expected, ("xlsx", key)

    pdf = client.get("/reports/financial.pdf", query_string=PERIOD)
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")


def test_sales_exports_share_one_population(client, app):
    build_dataset(app)
    login(client)
    rows = list(csv.reader(io.StringIO(
        client.get("/reports/sales.csv", query_string=PERIOD).get_data(as_text=True))))
    assert [row[0] for row in rows[1:]] == ["R-O2", "R-O1", "R-O4"]
    # O4 was created 31 May 22:30 UTC: it is 1 June in Tirana.
    assert rows[3][1] == "2026-06-01"
    assert sum(Decimal(row[5]) for row in rows[1:]) == Decimal("78.00")  # order totals
    sheet = load_workbook(io.BytesIO(client.get("/reports/sales.xlsx", query_string=PERIOD).data)).active
    assert [row[0] for row in sheet.iter_rows(min_row=2, values_only=True)] == ["R-O2", "R-O1", "R-O4"]
    summary = list(csv.reader(io.StringIO(
        client.get("/reports/summary.csv", query_string=PERIOD).get_data(as_text=True))))
    summary_values = {row[0]: row[1] for row in summary if len(row) == 2}
    assert Decimal(summary_values["net_sales"]) == EXPECTED["confirmed_revenue"]
    assert client.get("/reports/sales.pdf", query_string=PERIOD).data.startswith(b"%PDF")


def test_outstanding_cod_list_matches_engine_total(client, app):
    bid = build_dataset(app)
    with app.app_context():
        listed = ReportingService(bid).outstanding_cod_settlements(START_UTC, END_UTC)
        assert [row["settlement_number"] for row in listed] == ["R-S1"]
        assert sum(row["outstanding"] for row in listed) == EXPECTED["outstanding_courier_payments"]
    login(client)
    body = client.get("/reports/cod-settlements.csv", query_string=PERIOD).get_data(as_text=True)
    assert "R-S1" in body and "R-S2" not in body


def test_expense_period_uses_local_calendar_dates(app):
    """Regression: 31 May must not leak into June, and 30 June must be included."""
    bid = build_dataset(app)
    with app.app_context():
        may = FinancialEngine(bid).calculate(datetime(2026, 4, 30, 22, 0), START_UTC)
        assert may["recorded_expenses"] == Decimal("100.00")
        june = FinancialEngine(bid).calculate(START_UTC, END_UTC)
        assert june["recorded_expenses"] == Decimal("8.00")


def test_report_period_validation(client, app):
    login(client)
    assert client.get("/reports/financial.csv?start=2026-06-30&end=2026-06-01").status_code == 400
    assert client.get("/financial/?start=not-a-date").status_code == 400
    assert client.get("/reports/financial.doc").status_code == 400
