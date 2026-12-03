"""
Axis Bank savings account CSV statement parser.

CSV format (exported from Axis Net Banking):
  Tran Date,CHQNO,PARTICULARS,DR,CR,BAL,SOL

The file begins with several lines of account metadata before the CSV section.
Amount fields use leading-space decimal (no Indian-style commas).
Empty debit/credit cells are a single space, not blank.
"""

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from parsers.base import BaseParser, ParsedTxn

# Axis Bank IFSCs start with UTIB — present in every exported statement
_AXIS_IFSC_PREFIX = "utib"
_CSV_HEADER_START = "tran date"

_DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y"]


def _parse_date(s: str | None) -> date | None:
    s = (s or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(s: str | None) -> Decimal | None:
    """Parse an amount cell. Strips leading/trailing spaces. Returns None if blank."""
    if s is None:
        return None
    s = s.strip().replace(",", "")  # strip spaces + any stray commas
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_row(row: dict) -> ParsedTxn | None:
    txn_date = _parse_date(row.get("Tran Date"))
    if txn_date is None:
        return None

    description_raw = (row.get("PARTICULARS") or "").strip()
    if not description_raw:
        return None

    dr = _parse_amount(row.get("DR"))
    cr = _parse_amount(row.get("CR"))
    bal = _parse_amount(row.get("BAL"))

    ref_raw = (row.get("CHQNO") or "").strip()
    ref = None if (not ref_raw or ref_raw == "-") else ref_raw

    if dr is None and cr is None:
        return None

    # Credits positive, debits negative
    if cr and (not dr or dr == Decimal(0)):
        amount = cr
    elif dr and (not cr or cr == Decimal(0)):
        amount = -dr
    else:
        amount = (cr or Decimal(0)) - (dr or Decimal(0))

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
        balance=bal,
        reference=ref,
    )


class AxisSavingsCSVParser(BaseParser):
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".csv":
            return False
        try:
            # Only scan first ~3 KB — enough to hit the metadata header
            text = file.read_text(encoding="utf-8", errors="replace")[:3000].lower()
            return _AXIS_IFSC_PREFIX in text and _CSV_HEADER_START in text
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        text = file.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()

        # Skip metadata header; locate the CSV header row
        header_idx = next(
            (i for i, line in enumerate(lines) if line.lower().startswith(_CSV_HEADER_START)),
            None,
        )
        if header_idx is None:
            return []

        reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
        return [txn for row in reader if (txn := _parse_row(row)) is not None]
