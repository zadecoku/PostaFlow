from io import BytesIO, StringIO
from datetime import datetime, timedelta
import csv
from flask import Blueprint, render_template, request, abort, Response, send_file
from flask_login import login_required
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from ..tenant import current_business, require_permission
from ..models import Order, Expense, Shipment, CourierSettlement, ReturnRecord
from ..extensions import db
from ..financial.service import FinancialEngine
from ..reporting_service import ReportingService
from ..timeutils import business_timezone, local_midnight_to_utc_naive, utc_naive_to_local

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")


def period_bounds(business):
    start_text = request.args.get("start", "").strip()
    end_text = request.args.get("end", "").strip()
    zone = business_timezone(business)
    today = datetime.now(zone).date()
    try:
        start_date = datetime.strptime(start_text, "%Y-%m-%d").date() if start_text else today.replace(day=1)
        end_date = (
            datetime.strptime(end_text, "%Y-%m-%d").date() + timedelta(days=1)
            if end_text else (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        )
    except ValueError:
        abort(400)
    if end_date <= start_date:
        abort(400)
    return (
        local_midnight_to_utc_naive(start_date, zone),
        local_midnight_to_utc_naive(end_date, zone),
        start_date,
        end_date,
        zone,
    )


@reports_bp.route("/")
@login_required
def center():
    require_permission("view_sales_reports")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    service = ReportingService(business.id)
    financial = FinancialEngine(business.id).calculate(start, end)
    customer = service.customer_analytics(start, end)
    courier = service.courier_performance(start, end)
    cod = service.outstanding_cod_settlements(start, end)
    returns = service.return_analytics(start, end)
    inventory = service.inventory_valuation()
    movements = service.stock_movements(start, end)
    comparison = service.period_comparison(start, end)
    return render_template(
        "reports/center.html",
        start_display=start_date.strftime("%Y-%m-%d"),
        end_display=(end_date - timedelta(days=1)).strftime("%Y-%m-%d"),
        customer=customer,
        courier=courier,
        cod=cod,
        returns=returns,
        inventory=inventory,
        movements=movements,
        comparison=comparison,
        financial=financial,
    )


def _formula_safe(value):
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def report_summary(business, start, end):
    service = ReportingService(business.id)
    summary = service.sales_summary(start, end)
    sources = service.sales_by_source(start, end)
    cities = service.sales_by_city(start, end)
    products = service.product_performance(start, end)
    return summary, sources, cities, products


@reports_bp.route("/summary.csv")
@login_required
def summary_csv():
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, _start_date, _end_date, _zone = period_bounds(business)
    summary, sources, cities, products = report_summary(business, start, end)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Raporti", "Vlera"])
    for key, value in summary.items():
        writer.writerow([_formula_safe(key), str(value)])
    writer.writerow([])
    writer.writerow(["Burimi", "Porosi", "Shitje të përfunduara", "Mesatare"])
    for source, row in sources.items():
        writer.writerow([_formula_safe(source), row["order_count"], str(row["completed_sales"]), str(row["average_order_value"])])
    writer.writerow([])
    writer.writerow(["Qyteti", "Porosi", "Shitje të përfunduara", "Mesatare", "Kthime"])
    for city, row in cities.items():
        writer.writerow([_formula_safe(city), row["order_count"], str(row["completed_sales"]), str(row["average_order_value"]), row["returned_orders"]])
    writer.writerow([])
    writer.writerow(["Produkti", "Varianti", "SKU", "Njësi të shitura", "Shitje", "Kosto", "Fitim bruto", "Shkalla e kthimit"])
    for row in products:
        writer.writerow([
            _formula_safe(row["product_name"]),
            _formula_safe(row["variant"]),
            _formula_safe(row["sku"]),
            row["units_sold"],
            str(row["net_sales"]),
            str(row["cogs"]),
            str(row["gross_profit"]),
            str(row["return_rate"]),
        ])
    return Response(output.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=raporti-i-pergjithshem.csv",
    })


@reports_bp.route("/summary.xlsx")
@login_required
def summary_xlsx():
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, _zone = period_bounds(business)
    summary, sources, cities, products = report_summary(business, start, end)
    workbook = Workbook()
    workbook.remove(workbook.active)
    summary_sheet = workbook.create_sheet("Përmbledhje")
    summary_sheet.append(["Raporti", "Vlera"])
    for key, value in summary.items():
        summary_sheet.append([_formula_safe(key), str(value)])
    source_sheet = workbook.create_sheet("Sipas burimit")
    source_sheet.append(["Burimi", "Porosi", "Shitje të përfunduara", "Mesatare"])
    for source, row in sources.items():
        source_sheet.append([_formula_safe(source), row["order_count"], str(row["completed_sales"]), str(row["average_order_value"])])
    city_sheet = workbook.create_sheet("Sipas qytetit")
    city_sheet.append(["Qyteti", "Porosi", "Shitje të përfunduara", "Mesatare", "Kthime"])
    for city, row in cities.items():
        city_sheet.append([_formula_safe(city), row["order_count"], str(row["completed_sales"]), str(row["average_order_value"]), row["returned_orders"]])
    product_sheet = workbook.create_sheet("Produkte")
    product_sheet.append(["Produkti", "Varianti", "SKU", "Njësi", "Shitje", "Kosto", "Fitim bruto", "Shkalla kthimit"])
    for row in products:
        product_sheet.append([
            _formula_safe(row["product_name"]),
            _formula_safe(row["variant"]),
            _formula_safe(row["sku"]),
            row["units_sold"],
            str(row["net_sales"]),
            str(row["cogs"]),
            str(row["gross_profit"]),
            str(row["return_rate"]),
        ])
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(
        stream,
        as_attachment=True,
        download_name="raporti-i-pergjithshem.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def sales_rows(business, start, end, zone):
    orders = Order.query.filter(
        Order.business_id == business.id,
        Order.status == "delivered",
        Order.created_at >= start,
        Order.created_at < end,
    ).order_by(Order.created_at.desc()).all()
    header = ["Porosia", "Data", "Klienti", "Qyteti", "Burimi", "Totali", "Zbritja"]
    return [header] + [
        [_formula_safe(o.order_number), utc_naive_to_local(o.created_at, zone).strftime("%Y-%m-%d"), _formula_safe(o.customer.name), _formula_safe(o.customer.city),
         _formula_safe(o.source), str(o.total), str(o.discount)]
        for o in orders
    ]


@reports_bp.route("/sales.csv")
@login_required
def sales_csv():
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, _start_date, _end_date, zone = period_bounds(business)
    output = StringIO()
    csv.writer(output).writerows([
        [_formula_safe(value) for value in row]
        for row in sales_rows(business, start, end, zone)
    ])
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=raporti-shitjeve.csv"})


@reports_bp.route("/sales.xlsx")
@login_required
def sales_xlsx():
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, _start_date, _end_date, zone = period_bounds(business)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Shitjet"
    for row in sales_rows(business, start, end, zone):
        sheet.append([_formula_safe(value) for value in row])
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name="raporti-shitjeve.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@reports_bp.route("/sales.pdf")
@login_required
def sales_pdf():
    require_permission("view_financial_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    metrics = FinancialEngine(business.id).calculate(start, end)
    rows = sales_rows(business, start, end, zone)
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, rightMargin=32, leftMargin=32, topMargin=38, bottomMargin=38)
    styles = getSampleStyleSheet()
    try:
        pdfmetrics.registerFont(TTFont("AlbanianSans", r"C:\Windows\Fonts\arial.ttf"))
        font_name = "AlbanianSans"
    except Exception:
        font_name = "Helvetica"
    for style_name in ("Title", "Heading2", "Heading1", "Normal"):
        styles[style_name].fontName = font_name
    story = [
        Paragraph("PostaFlow", styles["Title"]),
        Paragraph(business.name, styles["Heading2"]),
        Paragraph("Raport i shitjeve", styles["Heading1"]),
        Paragraph(f"Periudha: {start_date.strftime('%d/%m/%Y')} - {(end_date-timedelta(days=1)).strftime('%d/%m/%Y')}", styles["Normal"]),
        Spacer(1, 12),
        Paragraph(f"Të ardhura të konfirmuara: {metrics['confirmed_revenue']} {business.currency}", styles["Normal"]),
        Paragraph(f"Fitim bruto: {metrics['gross_profit']} {business.currency}", styles["Normal"]),
        Paragraph(f"Zbritje: {metrics['discounts']} {business.currency}", styles["Normal"]),
        Spacer(1, 12),
    ]
    table = Table(rows[:50], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4F46E5")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (4, 1), (-1, -1), "RIGHT"),
    ]))
    story.append(table)
    story.append(Spacer(1, 12))
    story.append(Paragraph("Paragjykim: ky raport është mjet operativ, jo certifikim kontabël ose fiskal.", styles["Normal"]))
    doc.build(story)
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name="raporti-shitjeve.pdf", mimetype="application/pdf")


def _report_pdf(business, title, period_label, sections):
    stream = BytesIO()
    doc = SimpleDocTemplate(
        stream,
        pagesize=A4,
        rightMargin=32,
        leftMargin=32,
        topMargin=38,
        bottomMargin=38,
        title=f"{title} - {business.name}",
    )
    styles = getSampleStyleSheet()
    font_name = "Helvetica"
    try:
        for font_path in (r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            try:
                pdfmetrics.registerFont(TTFont("PostaFlowSans", font_path))
                font_name = "PostaFlowSans"
                break
            except Exception:
                continue
    except Exception:
        pass
    for style_name in ("Title", "Heading2", "Heading1", "Normal"):
        styles[style_name].fontName = font_name
    story = [
        Paragraph("PostaFlow", styles["Title"]),
        Paragraph(_formula_safe(business.name).lstrip("'"), styles["Heading2"]),
        Paragraph(title, styles["Heading1"]),
        Paragraph(f"Periudha: {period_label}", styles["Normal"]),
        Spacer(1, 12),
    ]
    for heading, rows in sections:
        story.append(Paragraph(heading, styles["Heading2"]))
        if rows:
            table = Table(rows, repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4F46E5")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(table)
        else:
            story.append(Paragraph("Nuk ka të dhëna për këtë periudhë.", styles["Normal"]))
        story.append(Spacer(1, 12))
    story.append(Paragraph(
        "Paragjykim: ky raport është mjet operativ, jo certifikim kontabël ose fiskal.",
        styles["Normal"],
    ))
    doc.build(story)
    stream.seek(0)
    return stream


@reports_bp.route("/summary.pdf")
@login_required
def summary_pdf():
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, _zone = period_bounds(business)
    summary, sources, cities, products = report_summary(business, start, end)
    sections = [
        ("Përmbledhja", [["Metrikë", "Vlera"]] + [[_formula_safe(k).lstrip("'"), str(v)] for k, v in summary.items()]),
        ("Sipas burimit", [["Burimi", "Porosi", "Shitje", "Mesatare"]] + [
            [_formula_safe(k).lstrip("'"), str(v["order_count"]), str(v["completed_sales"]), str(v["average_order_value"])]
            for k, v in sources.items()
        ]),
        ("Sipas qytetit", [["Qyteti", "Porosi", "Shitje", "Mesatare", "Kthime"]] + [
            [_formula_safe(k).lstrip("'"), str(v["order_count"]), str(v["completed_sales"]), str(v["average_order_value"]), str(v["returned_orders"])]
            for k, v in cities.items()
        ]),
        ("Produkte dhe variante", [["Produkti", "Varianti", "Njësi", "Shitje", "Kosto", "Fitim"]] + [
            [_formula_safe(r["product_name"]).lstrip("'"), _formula_safe(r["variant"]).lstrip("'"), str(r["units_sold"]), str(r["net_sales"]), str(r["cogs"]), str(r["gross_profit"])]
            for r in products
        ]),
    ]
    period_label = f"{start_date.strftime('%d/%m/%Y')} - {(end_date-timedelta(days=1)).strftime('%d/%m/%Y')}"
    stream = _report_pdf(business, "Raport i përgjithshëm", period_label, sections)
    return send_file(stream, as_attachment=True, download_name="raporti-i-pergjithshem.pdf", mimetype="application/pdf")


def _tabular_export(name, business, start, end, start_date, end_date, zone, sections):
    format_name = name.rsplit(".", 1)[-1]
    if format_name not in {"csv", "xlsx", "pdf"}:
        abort(400)
    if format_name == "csv":
        output = StringIO()
        writer = csv.writer(output)
        for heading, rows in sections:
            writer.writerow([heading])
            writer.writerows([[_formula_safe(value) for value in row] for row in rows])
            writer.writerow([])
        return Response(output.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": f"attachment; filename={name}",
        })
    if format_name == "xlsx":
        workbook = Workbook()
        workbook.remove(workbook.active)
        for index, (heading, rows) in enumerate(sections):
            sheet = workbook.create_sheet(title=heading[:31] if heading else f"Fleta {index + 1}")
            for row in rows:
                sheet.append([_formula_safe(value) for value in row])
        stream = BytesIO()
        workbook.save(stream)
        stream.seek(0)
        return send_file(stream, as_attachment=True, download_name=name,
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    period_label = f"{start_date.strftime('%d/%m/%Y')} - {(end_date-timedelta(days=1)).strftime('%d/%m/%Y')}"
    title = name.rsplit(".", 1)[0].replace("-", " ").replace("_", " ").title()
    stream = _report_pdf(business, title, period_label, sections)
    return send_file(stream, as_attachment=True, download_name=name, mimetype="application/pdf")


@reports_bp.route("/customer-analytics.<string:format>")
@reports_bp.route("/customers.<string:format>")
@login_required
def customer_analytics_export(format):
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    data = ReportingService(business.id).customer_analytics(start, end)
    rows = [["Klienti", "Telefoni", "Qyteti", "Porosi", "Shpenzimi neto"]]
    rows += [[r["customer_name"], r["phone"], r["city"], r["order_count"], str(r["net_spend"])] for r in data["customers"]]
    sections = [("Analitika e klientëve", rows),
                ("Shkalla e blerjeve të përsëritura", [
                    ["Klientë", "Klientë të përsëritur", "Shkalla"],
                    [str(data["customer_count"]), str(data["repeat_customer_count"]), f"{data['repeat_purchase_rate']}%"],
                ])]
    return _tabular_export(f"analitika-klienteve.{format}", business, start, end, start_date, end_date, zone, sections)


@reports_bp.route("/courier-performance.<string:format>")
@reports_bp.route("/couriers.<string:format>")
@login_required
def courier_performance_export(format):
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    data = ReportingService(business.id).courier_performance(start, end)
    rows = [["Korrieri", "Dërgesa", "Të dorëzuara", "Të kthyer", "Suksesi %"]]
    rows += [[r["courier_name"], r["shipment_count"], r["delivered_count"], r["returned_count"], str(r["delivery_success_rate"])] for r in data]
    return _tabular_export(f"performanca-korriereve.{format}", business, start, end, start_date, end_date, zone,
                           [("Performanca e korrierëve", rows)])


@reports_bp.route("/cod-settlements.<string:format>")
@reports_bp.route("/cod.<string:format>")
@login_required
def cod_settlements_export(format):
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    data = ReportingService(business.id).outstanding_cod_settlements(start, end)
    rows = [["Rakordimi", "Korrieri", "Data", "Borxh", "Statusi"]]
    rows += [[r["settlement_number"], r["courier_name"], r["settlement_date"].isoformat(), str(r["outstanding"]), r["status"]] for r in data]
    return _tabular_export(f"rakordime-cod.{format}", business, start, end, start_date, end_date, zone,
                           [("Rakordimet COD të papërfunduara", rows)])


@reports_bp.route("/return-analytics.<string:format>")
@reports_bp.route("/returns.<string:format>")
@login_required
def return_analytics_export(format):
    require_permission("view_sales_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    data = ReportingService(business.id).return_analytics(start, end)
    rows = [
        ["Metrikë", "Vlera"],
        ["Kthime", data["return_count"]],
        ["Kthime të pjesshme", data["partial_return_count"]],
        ["Kthime të dëmtuara", data["damaged_return_count"]],
        ["Rimbursime totale", str(data["total_refunds"])],
        ["Rimbursime pjesshme", str(data["partial_return_refunds"])],
        ["Rimbursime të dëmtuara", str(data["damaged_return_refunds"])],
    ]
    return _tabular_export(f"analitika-kthimeve.{format}", business, start, end, start_date, end_date, zone,
                           [("Analitika e kthimeve", rows)])


@reports_bp.route("/inventory.<string:format>")
@reports_bp.route("/inventory-report.<string:format>")
@login_required
def inventory_report_export(format):
    require_permission("view_products", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    service = ReportingService(business.id)
    valuation = service.inventory_valuation()
    movements = service.stock_movements(start, end)
    rows = [["Produkti", "SKU", "Varianti", "Fizik", "Rezervuar", "Kosto", "Vlerësimi"]]
    rows += [[r["product_name"], r["sku"], r["variant"], r["physical_stock"], r["reserved_stock"], str(r["purchase_cost"]), str(r["valuation"])] for r in valuation["items"]]
    movement_rows = [["Data", "Produkti", "SKU", "Lëvizja", "Ndryshimi", "Arsyeja"]]
    movement_rows += [[m["created_at"].strftime("%Y-%m-%d %H:%M"), m["product_name"], m["sku"], m["movement_type"], m["quantity_change"], m["reason"]] for m in movements]
    sections = [
        ("Vlerësimi i inventarit", [["Vlerësimi total", str(valuation["total_valuation"])], [], *rows]),
        ("Lëvizjet e stokut", movement_rows),
    ]
    return _tabular_export(f"raporti-inventarit.{format}", business, start, end, start_date, end_date, zone, sections)


@reports_bp.route("/financial.<string:format>")
@reports_bp.route("/financial-report.<string:format>")
@login_required
def financial_report_export(format):
    require_permission("view_financial_reports", "export_business_data")
    business = current_business()
    start, end, start_date, end_date, zone = period_bounds(business)
    metrics = FinancialEngine(business.id).calculate(start, end)
    rows = [["Metrikë financiare", "Vlera"]]
    rows += [[key, str(value)] for key, value in metrics.items()]
    return _tabular_export(f"raporti-financiar.{format}", business, start, end, start_date, end_date, zone,
                           [("Integrimi financiar", rows)])
