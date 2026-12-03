"""
Digital Gold & Silver Tax Invoice PDF parser (MMTC-PAMP, Paytm / Zarivault).

Supports:
  1. MMTC-PAMP Tax Invoices (Gold & Silver, legacy "MMTC-PAMP Invoice Number:" and newer "Invoice Number:")
  2. Zarivault (Paytm Gold / Silver) v1 invoices ("Invoice No: ...", "Invoice Total ...")
  3. Zarivault (Paytm Gold / Silver) v2 tabular invoices ("Invoice number" header, "₹rate/g", "₹total\nTotal")
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber


@dataclass(frozen=True)
class ParsedMetalInvoice:
    invoice_no: str
    order_id: str | None
    invoice_date: date
    metal: str                  # "gold" | "silver"
    purity: str                 # "24K" | "999"
    grams: Decimal
    rate_per_gram: Decimal
    total_invoice_value: Decimal


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").strip())


def _parse_mmtc_pamp(text: str) -> ParsedMetalInvoice | None:
    if "MMTC-PAMP" not in text or "Invoice Number" not in text:
        return None

    inv_m = re.search(
        r"(?:MMTC-PAMP\s+)?Invoice\s+Number\s*:\s*([A-Z0-9-]+)",
        text,
        re.I,
    )
    if not inv_m:
        return None
    invoice_no = inv_m.group(1).strip()

    order_m = re.search(r"Order(?:\s+ID)?\s*:\s*#?([A-Z0-9-]+)", text, re.I)
    if not order_m:
        order_m = re.search(r"MMTC-PAMP\s+Reference\s+No\s*:\s*([A-Z0-9-]+)", text, re.I)
    order_id = order_m.group(1).strip() if order_m else None

    date_m = re.search(r"Invoice\s+Date\s*:\s*(\d{2}-\d{2}-\d{4})", text, re.I)
    if not date_m:
        return None
    try:
        invoice_date = datetime.strptime(date_m.group(1), "%d-%m-%Y").date()
    except ValueError:
        return None

    item_m = re.search(
        r"(?P<desc>.*?\bPurity\s+(?P<metal>Gold|Silver)\b[^\n]*?)\s+"
        r"(?P<grams>\d+(?:\.\d+)?)\s+"
        r"Rs\.?\s*(?P<rate>[\d,]+(?:\.\d+)?)\s+"
        r"Rs\.?\s*(?P<amt>[\d,]+(?:\.\d+)?)",
        text,
        re.I,
    )
    if not item_m:
        return None

    metal = item_m.group("metal").lower()
    purity = "999" if metal == "silver" else "24K"
    try:
        grams = _dec(item_m.group("grams"))
        rate_per_gram = _dec(item_m.group("rate"))
    except InvalidOperation:
        return None

    total_m = re.search(
        r"Total\s+Invoice\s+Value\s+(?:Rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)",
        text,
        re.I,
    )
    if total_m:
        try:
            total_value = _dec(total_m.group(1))
        except InvalidOperation:
            total_value = grams * rate_per_gram
    else:
        total_value = grams * rate_per_gram

    if grams <= 0:
        return None

    return ParsedMetalInvoice(
        invoice_no=invoice_no,
        order_id=order_id,
        invoice_date=invoice_date,
        metal=metal,
        purity=purity,
        grams=grams,
        rate_per_gram=rate_per_gram,
        total_invoice_value=total_value,
    )


def _parse_zarivault_v1(text: str) -> ParsedMetalInvoice | None:
    """Zarivault layout with 'Invoice No: ...' and 'Invoice Total ...'."""
    inv_m = re.search(r"Invoice\s+No\s*:\s*([A-Z0-9-]+)", text, re.I)
    date_m = re.search(r"Invoice\s+Date\s*:\s*(\d{2}-\d{2}-\d{4})", text, re.I)
    if not inv_m or not date_m:
        return None

    invoice_no = inv_m.group(1).strip()
    try:
        invoice_date = datetime.strptime(date_m.group(1), "%d-%m-%Y").date()
    except ValueError:
        return None

    order_m = re.search(r"Order\s+ID\s*:\s*([A-Z0-9-]+)", text, re.I)
    order_id = order_m.group(1).strip() if order_m else None

    # "24k Gold (HSN Code: 71081300) 0.374 12980.66 4854.36"
    item_m = re.search(
        r"(?P<desc>.*?\b(?P<metal>Gold|Silver)\b[^\n]*?)\s+"
        r"(?P<grams>\d+(?:\.\d+)?)\s+"
        r"(?:Rs\.?|₹)?\s*(?P<rate>[\d,]+(?:\.\d+)?)(?:/g)?\s+"
        r"(?:Rs\.?|₹)?\s*(?P<amt>[\d,]+(?:\.\d+)?)",
        text,
        re.I,
    )
    if not item_m:
        return None

    metal = item_m.group("metal").lower()
    purity = "999" if metal == "silver" else "24K"
    try:
        grams = _dec(item_m.group("grams"))
        rate_per_gram = _dec(item_m.group("rate"))
    except InvalidOperation:
        return None

    total_m = re.search(
        r"Invoice\s+Total\s+(?:Rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)",
        text,
        re.I,
    )
    if total_m:
        try:
            total_value = _dec(total_m.group(1))
        except InvalidOperation:
            total_value = grams * rate_per_gram
    else:
        total_value = grams * rate_per_gram

    if grams <= 0:
        return None

    return ParsedMetalInvoice(
        invoice_no=invoice_no,
        order_id=order_id,
        invoice_date=invoice_date,
        metal=metal,
        purity=purity,
        grams=grams,
        rate_per_gram=rate_per_gram,
        total_invoice_value=total_value,
    )


def _parse_zarivault_v2(text: str) -> ParsedMetalInvoice | None:
    """Zarivault tabular layout where column values appear on the line below headers."""
    # Line after "Invoice number" ends with the alphanumeric invoice code (e.g. ZVTjTy5BFQwTima)
    inv_m = re.search(
        r"Invoice\s+number\s*\n[^\n]*?\b([A-Za-z0-9-]{8,})\s*(?:\n|$)",
        text,
        re.I,
    )
    if not inv_m:
        return None
    invoice_no = inv_m.group(1).strip()

    # "Order ID Payment Reference Number Invoice date & time\n26387150688 ... 25-12-2025, 03:12 AM"
    order_date_m = re.search(
        r"Order\s+ID[^\n]*Invoice\s+date[^\n]*\n\s*([A-Z0-9-]+)[^\n]*?(\d{2}-\d{2}-\d{4})",
        text,
        re.I,
    )
    if not order_date_m:
        return None
    order_id = order_date_m.group(1).strip()
    try:
        invoice_date = datetime.strptime(order_date_m.group(2), "%d-%m-%Y").date()
    except ValueError:
        return None

    # "24k Gold\n0.3424 ₹14177.98954/g ₹4854.36\n(HSN Code: 71081300)"
    item_m = re.search(
        r"\b(?P<metal>Gold|Silver)\b[^\n]*\n\s*"
        r"(?P<grams>\d+(?:\.\d+)?)\s+"
        r"(?:Rs\.?|₹)?\s*(?P<rate>[\d,]+(?:\.\d+)?)/g\s+"
        r"(?:Rs\.?|₹)?\s*(?P<amt>[\d,]+(?:\.\d+)?)",
        text,
        re.I,
    )
    if not item_m:
        return None

    metal = item_m.group("metal").lower()
    purity = "999" if metal == "silver" else "24K"
    try:
        grams = _dec(item_m.group("grams"))
        rate_per_gram = _dec(item_m.group("rate"))
    except InvalidOperation:
        return None

    # "₹5000\nTotal" or "₹4960\nTotal"
    total_m = re.search(
        r"(?:Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*\n\s*Total\b",
        text,
        re.I,
    )
    if total_m:
        try:
            total_value = _dec(total_m.group(1))
        except InvalidOperation:
            total_value = grams * rate_per_gram
    else:
        total_value = grams * rate_per_gram

    if grams <= 0:
        return None

    return ParsedMetalInvoice(
        invoice_no=invoice_no,
        order_id=order_id,
        invoice_date=invoice_date,
        metal=metal,
        purity=purity,
        grams=grams,
        rate_per_gram=rate_per_gram,
        total_invoice_value=total_value,
    )


def parse_mmtc_pamp_invoice(file_path: Path | str) -> ParsedMetalInvoice | None:
    """Parse an MMTC-PAMP or Zarivault (Paytm Gold/Silver) Tax Invoice PDF."""
    path = Path(file_path)
    try:
        with pdfplumber.open(path) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        return None

    if "MMTC-PAMP" in text:
        return _parse_mmtc_pamp(text)
    if "ZARIVAULT" in text.upper():
        return _parse_zarivault_v1(text) or _parse_zarivault_v2(text)
    return None
