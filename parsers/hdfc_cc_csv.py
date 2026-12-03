"""
HDFC Bank credit card CSV statement parser (Tata Neu / NeuCoins variant).

HDFC CC exports use a compound `~|~` separator — not a standard CSV dialect.
Each line is split on the literal string "~|~".

Transaction header:
  Transaction type~|~Primary / Addon Customer Name~|~DATE~|~Description~|~AMT~|~Debit /Credit~|~Base NeuCoins*

Date  : DD/MM/YYYY HH:MM:SS  →  date only (time discarded)
Amount: Indian comma format, always positive in the file
Sign  : Debit /Credit field empty → purchase (negative)
        Debit /Credit field "Cr"  → payment/refund (positive)
"""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from parsers.base import BaseParser, ParsedTxn, StatementSummary

_SEP = "~|~"
# Markers unique to the HDFC CC NeuCoins export
_DETECT_MARKERS = {"neucoins", "transaction type", "debit /credit"}
_TXN_HEADER_MARKER = "transaction type"
_DATE_FORMATS = ["%d/%m/%Y %H:%M:%S", "%d/%m/%Y"]
# "Card No: 6529 26XX XXXX 3410" — last4 is the trailing digit group
_CARD_NO_RE = re.compile(r"Card No[:\s]*[\dXx ]*?(\d{4})\s*$")


def _parse_date(s: str | None) -> date | None:
    s = (s or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _split(line: str) -> list[str]:
    return [f.strip() for f in line.rstrip("\n").split(_SEP)]


def _parse_row(fields: list[str]) -> ParsedTxn | None:
    # [type, name, datetime_str, description, amount, dr_cr, neucoins, ...]
    if len(fields) < 6:
        return None

    txn_date = _parse_date(fields[2])
    if txn_date is None:
        return None

    description_raw = fields[3].strip()
    if not description_raw:
        return None

    amount_val = _parse_amount(fields[4])
    if amount_val is None:
        return None

    is_credit = fields[5].strip().lower() in {"cr", "credit"}
    amount = amount_val if is_credit else -amount_val

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
    )


def _extract_summary(lines: list[str]) -> StatementSummary | None:
    total_due: Decimal | None = None
    min_due: Decimal | None = None
    due_date: date | None = None
    stmt_date: date | None = None
    last4: str | None = None

    for line in lines[:25]:
        if _SEP in line:
            fields = _split(line)
            if len(fields) >= 2:
                key = fields[0].strip().lower()
                val = fields[1].strip()
                if key == "total amount due":
                    total_due = _parse_amount(val)
                elif key == "minimum amount due":
                    min_due = _parse_amount(val)
                elif key == "statement date":
                    stmt_date = _parse_date(val.split()[0])
                elif key == "payment due date":
                    due_date = _parse_date(val.split()[0])
        cm = _CARD_NO_RE.search(line)
        if cm:
            last4 = cm.group(1)

    if total_due is None or due_date is None:
        return None
    return StatementSummary(
        total_due=total_due,
        min_due=min_due,
        due_date=due_date,
        statement_period="",
        statement_date=stmt_date,
        last4=last4,
    )


class HdfcCCCSVParser(BaseParser):
    bank_name = "HDFC Bank"
    account_type = "credit_card"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".csv":
            return False
        try:
            text = file.read_text(encoding="utf-8", errors="replace")[:3000].lower()
            return _SEP in text and all(m in text for m in _DETECT_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()

        # Find the transaction header line
        header_idx = next(
            (i for i, line in enumerate(lines)
             if _TXN_HEADER_MARKER in line.lower() and _SEP in line),
            None,
        )
        if header_idx is None:
            return []

        txns = []
        for line in lines[header_idx + 1:]:
            if not line.strip() or _SEP not in line:
                continue
            fields = _split(line)
            if fields[0].lower() in {"opening neucoins", "reward points summary"}:
                break
            txn = _parse_row(fields)
            if txn is not None:
                txns.append(txn)
        return txns

    def statement_summary(self, file: Path) -> StatementSummary | None:
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        return _extract_summary(lines)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        """Total Amount Due, as of the Statement Date (falls back to due date)."""
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
