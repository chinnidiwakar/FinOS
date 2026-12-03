"""
Axis Bank credit card XLSX statement parser.

Export format (Axis Net Banking → Download → Excel):
  Row 6  (0-indexed):  Date | Transaction Details | (merged) | Amount (INR) | Debit/Credit | (merged)
  Rows 7+:             transaction data
  Last row:            ** End of Statement **

Date  : "03 Apr '26"  →  %d %b '%y
Amount: "₹ 11,370.07" →  strip ₹ + commas
Sign  : "Debit" → negative  |  "Credit" → positive
"""

import itertools
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl

from parsers.base import BaseParser, ParsedTxn, StatementSummary

_DATE_FORMATS = ["%d %b '%y", "%d %b %Y"]
_AXIS_CC_MARKERS = {"axis bank", "credit card"}
_HEADER_COL0 = "date"
_END_MARKER = "** end of statement **"
# "Credit Card Number: 4111XXXXXXXX1689" — last4 is the trailing digit group
_CARD_NO_RE = re.compile(r"Credit Card Number:\s*[\dXx]*?(\d{4})\s*$")


def _parse_date(s: str | None) -> date | None:
    s = (s or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(s: str | None) -> Decimal | None:
    if s is None:
        return None
    s = str(s).strip().lstrip("₹").strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_row(row: tuple) -> ParsedTxn | None:
    # (date, description, merged, amount, debit_credit, merged)
    txn_date = _parse_date(str(row[0]) if row[0] else None)
    if txn_date is None:
        return None

    description_raw = str(row[1] or "").strip()
    if not description_raw:
        return None

    amount_val = _parse_amount(row[3])
    if amount_val is None:
        return None

    dc = str(row[4] or "").strip().lower()
    amount = amount_val if dc == "credit" else -amount_val

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
    )


def _extract_summary(rows: list[tuple]) -> StatementSummary | None:
    total_due: Decimal | None = None
    min_due:   Decimal | None = None
    due_date:  date    | None = None  # fallback only — weeks later than the balance's as-of date
    stmt_date: date    | None = None  # statement month-end — when the balance is actually "as of"
    period:    str = ""
    last4:     str | None = None

    for row in rows[:10]:
        for cell in row:
            if not cell:
                continue
            text = str(cell)
            # "Total Payment Due \n₹ 48,222.74"
            if "Total Payment Due" in text or "Total Amount Due" in text:
                parts = text.split("₹")
                if len(parts) > 1:
                    total_due = _parse_amount("₹" + parts[-1].strip())
            # "Minimum Payment Due\n₹ 1,871.00"
            if "Minimum Payment Due" in text or "Minimum Amount Due" in text:
                parts = text.split("₹")
                if len(parts) > 1:
                    min_due = _parse_amount("₹" + parts[-1].strip())
            # "Payment Due Date\n08 May '26"
            if "Payment Due Date" in text:
                parts = text.split("\n")
                if len(parts) > 1:
                    due_date = _parse_date(parts[-1].strip())
            # "Selected Statement Month\nApr 2026"
            if "Selected Statement Month" in text and stmt_date is None:
                parts = text.split("\n")
                if len(parts) > 1:
                    month_str = parts[-1].strip()
                    period = month_str
                    try:
                        import calendar
                        d = datetime.strptime(month_str, "%b %Y")
                        last_day = calendar.monthrange(d.year, d.month)[1]
                        stmt_date = date(d.year, d.month, last_day)
                    except ValueError:
                        pass
            # "Axis Bank Select Credit Card Monthly Statement\nCredit Card Number: 4111XXXXXXXX1689"
            cm = _CARD_NO_RE.search(text)
            if cm:
                last4 = cm.group(1)

    if total_due is None or due_date is None:
        return None
    return StatementSummary(
        total_due=total_due,
        min_due=min_due,
        due_date=due_date,
        statement_period=period,
        statement_date=stmt_date,
        last4=last4,
    )


class AxisCCXLSXParser(BaseParser):
    bank_name = "Axis Bank"
    account_type = "credit_card"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".xlsx":
            return False
        try:
            wb = openpyxl.load_workbook(file, read_only=True, data_only=True)
            ws = wb.active
            for row in itertools.islice(ws.iter_rows(values_only=True), 5):
                text = " ".join(str(c).lower() for c in row if c).strip()
                if all(m in text for m in _AXIS_CC_MARKERS):
                    return True
            return False
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        wb = openpyxl.load_workbook(file, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))

        header_idx = next(
            (i for i, row in enumerate(rows)
             if row[0] and str(row[0]).strip().lower() == _HEADER_COL0),
            None,
        )
        if header_idx is None:
            return []

        txns = []
        for row in rows[header_idx + 1:]:
            if row[0] and _END_MARKER in str(row[0]).lower():
                break
            txn = _parse_row(row)
            if txn is not None:
                txns.append(txn)
        return txns

    def statement_summary(self, file: Path) -> StatementSummary | None:
        wb = openpyxl.load_workbook(file, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        return _extract_summary(rows)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        """Total Payment Due, as of the statement month-end (falls back to due date)."""
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
