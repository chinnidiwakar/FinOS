"""
MMTC-PAMP Digital Gold & Silver Tax Invoice PDF parser (Paytm Gold / Silver, etc.).

Extracts invoice number, order ID, invoice date, metal ('gold' | 'silver'),
purity, grams, pre-tax rate per gram, IGST/CGST+SGST, and total invoice value.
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


def parse_mmtc_pamp_invoice(file_path: Path | str) -> ParsedMetalInvoice | None:
    """Parse an MMTC-PAMP Tax Invoice PDF. Returns None if not a valid invoice."""
    path = Path(file_path)
    try:
        with pdfplumber.open(path) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        return None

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

    # Line item: "24K 99.99% Purity Gold (HSN Code: 71081300) 1 Rs.4752.5 Rs.4752.50"
    # or Silver: "... Purity Silver (HSN Code: 7106...) 10 Rs.95.00 Rs.950.00"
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
        r"Total\s+Invoice\s+Value\s+Rs\.?\s*([\d,]+(?:\.\d+)?)",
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
