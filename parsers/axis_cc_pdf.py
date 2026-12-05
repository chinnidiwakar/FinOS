"""
Axis Bank Credit Card PDF statement parser.

Password scheme (per bank email): first 4 letters of name on card (UPPERCASE)
+ DOB in DDMM format. Example: name "Rohan Verma", DOB 15-Mar → "ROHA1503".
Option 2: first 4 letters UPPERCASE + card last-4 digits.

Page structure (verified against axis_neo.pdf / axis_select.pdf):
  Page 1: "NEO CREDIT CARD STATEMENT" / "SELECT CREDIT CARD STATEMENT"
           PAYMENT SUMMARY block (one data line)
           "DATE TRANSACTION DETAILS MERCHANT CATEGORY AMOUNT (Rs.)"
           Transaction rows: "DD/MM/YYYY  <description>  <amount> Dr|Cr"
           "**** End of Statement ****"

Sign convention:
  Row ends "Cr" → credit/payment → positive
  Row ends "Dr" → debit/purchase → negative

Payment Summary line format:
  "<total> Dr  <min> Dr  <from_date> - <to_date>  <due_date>  <gen_date>"
  (or all on one line with fields in the same order as the header)
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary
from parsers.reference import extract_reference_value

_DATE_FMT_SLASH = "%d/%m/%Y"
_AXIS_MARKERS = {"axis bank", "credit card statement"}
_TXN_DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})\s+(.+?)\s+([\d,]+\.\d{2})\s+(Dr|Cr)\s*$", re.IGNORECASE)
_END_MARKER = "**** end of statement ****"

# Payment Summary header order:
# Total Payment Due | Minimum Payment Due | Statement Period | Payment Due Date | Gen Date
_SUMMARY_RE = re.compile(
    r"([\d,]+(?:\.\d+)?)\s+Dr\s+"   # total
    r"([\d,]+(?:\.\d+)?)\s+Dr\s+"   # min
    r"(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})\s+"  # period from-to
    r"(\d{2}/\d{2}/\d{4})",         # due date
)
_CARD_RE = re.compile(r"(\d{6})\*+(\d{4})")
_PAYMENT_KEYWORDS = ("payment", "pymt", "bppy", "card payment")


def _parse_date(s: str) -> date | None:
    s = s.strip()
    try:
        return datetime.strptime(s, _DATE_FMT_SLASH).date()
    except ValueError:
        return None


def _parse_amount(s: str) -> Decimal | None:
    s = s.strip().replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _extract_txns_from_text(text: str) -> list[ParsedTxn]:
    txns: list[ParsedTxn] = []
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if "DATE" in stripped and "TRANSACTION DETAILS" in stripped:
            in_table = True
            continue
        if _END_MARKER in stripped.lower():
            in_table = False
        if not in_table:
            continue
        m = _TXN_DATE_RE.match(stripped)
        if not m:
            continue
        raw_date, desc, amt_str, dr_cr = m.groups()
        txn_date = _parse_date(raw_date)
        if txn_date is None:
            continue
        amount = _parse_amount(amt_str)
        if amount is None or amount == 0:
            continue
        is_credit = dr_cr.lower() == "cr"
        signed = amount if is_credit else -amount
        from api.models.transactions import TxnType
        # A credit can be a card payment or a merchant refund.  Only the
        # former may settle a bill; treating every Cr row as a payment lets a
        # refund incorrectly close an outstanding statement.
        txn_type = (
            TxnType.cc_payment
            if is_credit and any(k in desc.lower() for k in _PAYMENT_KEYWORDS)
            else TxnType.refund if is_credit else TxnType.standard
        )
        ref = extract_reference_value(desc.replace("\n", ""))
        txns.append(ParsedTxn(
            txn_date=txn_date,
            amount=signed,
            description_raw=desc.strip(),
            reference=ref,
            extra={"txn_type": txn_type},
        ))
    return txns


def _extract_summary(text: str, pages_text: list[str]) -> StatementSummary | None:
    m = _SUMMARY_RE.search(text)
    if not m:
        return None
    total = _parse_amount(m.group(1))
    min_due = _parse_amount(m.group(2))
    period_from = _parse_date(m.group(3))
    period_to = _parse_date(m.group(4))
    due_date = _parse_date(m.group(5))

    if total is None or due_date is None:
        return None

    period = ""
    if period_from and period_to:
        period = f"{period_from.strftime('%d %b %Y')} to {period_to.strftime('%d %b %Y')}"

    last4: str | None = None
    for pt in pages_text:
        cm = _CARD_RE.search(pt)
        if cm:
            last4 = cm.group(2)
            break

    return StatementSummary(
        total_due=total,
        min_due=min_due,
        due_date=due_date,
        statement_period=period,
        statement_date=period_to,
        last4=last4,
    )


class AxisCCPDFParser(BaseParser):
    bank_name = "Axis Bank"
    account_type = "credit_card"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return all(m in text for m in _AXIS_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or ""
        txns: list[ParsedTxn] = []
        with pdfplumber.open(file, password=pw) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                txns.extend(_extract_txns_from_text(text))
        return txns

    def statement_summary(self, file: Path) -> StatementSummary | None:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            pages_text = [p.extract_text() or "" for p in pdf.pages]
        full = "\n".join(pages_text)
        return _extract_summary(full, pages_text)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
