"""Shared helpers for CSV/XLSX exports.

Spreadsheet applications treat a cell that begins with =, +, -, @, a tab or a
carriage return as a formula ("CSV/formula injection"); openpyxl also stores
such strings as formulas. Every user-controlled text value written to an export
goes through `formula_safe`. Numbers (and plain numeric strings such as
"-12.50") are left unchanged so they stay numeric.
"""
import re
from decimal import Decimal

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_NUMERIC = re.compile(r"^[+-]?\d+(\.\d+)?$")


def formula_safe(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float, Decimal)):
        return value
    text = str(value)
    if text.startswith(FORMULA_PREFIXES) and not _NUMERIC.match(text):
        return "'" + text
    return text


def safe_row(row):
    return [formula_safe(value) for value in row]


PDF_FONT_PATHS = (r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def pdf_font_name():
    """Register a Unicode font for Albanian characters (ë, ç); fall back to Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for font_path in PDF_FONT_PATHS:
        try:
            pdfmetrics.registerFont(TTFont("PostaFlowSans", font_path))
            return "PostaFlowSans"
        except Exception:
            continue
    return "Helvetica"
