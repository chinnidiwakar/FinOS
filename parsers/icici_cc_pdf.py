"""
ICICI Bank Credit Card PDF statement parser.

Password scheme (per bank email): first 4 letters of name on card (lowercase)
+ DOB in DDMM format. Example: name "Rohan Verma", DOB 15-Mar → "roha1503".
The candidate_passwords() service generates this; the parser only needs the
already-derived password passed via self._password.

Page structure (verified against amazon_icici.pdf sample):
  Page 1: header + STATEMENT SUMMARY block + spends table + footer
  Pages 2+: T&C / offers / additional pages (no more txn rows)

Spends table columns (text extraction, not table):
  DD/MM/YYYY  <SerNo>  <Description>  <RewardPts>  [<intl-amt>]  <Amount> [CR]

Sign convention:
  Rows ending with " CR" (case-insensitive) → credit/inflow → positive
  All other rows → debit/outflow → negative

Summary extraction (page 1 text):
  "PAYMENT DUE DATE\n<date>"     → due_date
  "Total Amount due\n`<amount>"  → total_due
  "`<amount>" after "Minimum Amount due" → min_due
  "Statement period : <from> to <to>"   → statement_period
  Card number: "4315XXXXXXXX5008" pattern → last4
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary
from parsers.reference import extract_reference_value

_DATE_FMT = "%d/%m/%Y"
_SUMMARY_DATE_FMTS = ["%B %d, %Y", "%d %B, %Y", "%d %B %Y"]
_ICICI_MARKERS = {"icici bank", "credit card"}
_PAYMENT_KEYWORDS = ("payment", "pymt", "bppy", "card payment")

_TXN_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\s+"   # date
    r"(\d+)\s+"                   # serial number (ignore)
    r"(.+?)\s+"                   # description
    r"\d+\s+"                     # reward points (ignore)
    r"([\d,]+(?:\.\d+)?(?:\s+CR)?)\s*$",  # amount [CR]
    re.IGNORECASE,
)

# ICICI sometimes has intl-amount between reward pts and final amount; allow that
_TXN_RE2 = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\s+"
    r"\d+\s+"
    r"(.+?)\s+"
    r"\d+\s+"                      # reward pts
    r"(?:[\d,]+\.\d+\s+)?"        # optional intl-amount
    r"([\d,]+(?:\.\d+)?)\s*(CR)?\s*$",
    re.IGNORECASE,
)


def _parse_date(s: str) -> date | None:
    s = s.strip()
    try:
        return datetime.strptime(s, _DATE_FMT).date()
    except ValueError:
        return None


def _parse_summary_date(s: str) -> date | None:
    s = s.strip()
    for fmt in _SUMMARY_DATE_FMTS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(s: str) -> Decimal | None:
    s = s.strip().replace(",", "").lstrip("`").lstrip("₹").lstrip("C").strip()
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _extract_txns_from_text(text: str) -> list[ParsedTxn]:
    txns: list[ParsedTxn] = []
    for line in text.splitlines():
        line = line.strip()
        m = _TXN_RE2.match(line)
        if not m:
            continue
        raw_date, desc, amt_str, cr_flag = m.group(1), m.group(2), m.group(3), m.group(4)
        txn_date = _parse_date(raw_date)
        if txn_date is None:
            continue
        amount = _parse_amount(amt_str)
        if amount is None or amount == 0:
            continue
        desc = desc.strip()
        is_credit = bool(cr_flag)
        signed = amount if is_credit else -amount
        # A CR row is not necessarily a card payment: merchant refunds and
        # reversals are credits too, and must not be allowed to settle a bill.
        from api.models.transactions import TxnType
        txn_type = (
            TxnType.cc_payment
            if is_credit and any(k in desc.lower() for k in _PAYMENT_KEYWORDS)
            else TxnType.refund if is_credit else TxnType.standard
        )
        ref = extract_reference_value(desc.replace("\n", ""))
        txns.append(ParsedTxn(
            txn_date=txn_date,
            amount=signed,
            description_raw=desc,
            reference=ref,
            extra={"txn_type": txn_type},
        ))
    return txns


def _extract_summary(text: str) -> StatementSummary | None:
    # Payment due date — header may appear as doubled glyphs "PPAAYYMMEENNTT DDUUEE DDAATTEE"
    due_date: date | None = None
    m = re.search(
        r"(?:PAYMENT DUE DATE|PPAAYYMMEENNTT\s+DDUUEE\s+DDAATTEE)\s*\n\s*(\w+\s+\d+,?\s*\d{4})",
        text, re.IGNORECASE,
    )
    if m:
        due_date = _parse_summary_date(m.group(1))

    # Total amount due — any currency prefix (`/₹/C) before the number
    total_due: Decimal | None = None
    m = re.search(r"Total Amount due\s*\n\s*[`₹C]?\s*([\d,]+(?:\.\d+)?)", text, re.IGNORECASE)
    if m:
        total_due = _parse_amount(m.group(1))

    # Min amount due — on same line as "Minimum Amount due", next line has the value
    min_due: Decimal | None = None
    m = re.search(r"Minimum Amount due.*?\n\s*[`₹C]?\s*([\d,]+(?:\.\d+)?)", text, re.IGNORECASE)
    if m:
        min_due = _parse_amount(m.group(1))

    # Statement period — end date is when the balance is "as of" (due_date is weeks later)
    period: str = ""
    statement_date: date | None = None
    m = re.search(r"Statement period\s*:\s*(.+?)(?:\s*l\b|\n)", text, re.IGNORECASE)
    if m:
        period = m.group(1).strip()
        dm = re.search(r"to\s+(\w+\s+\d+,?\s*\d{4})\s*$", period, re.IGNORECASE)
        if dm:
            statement_date = _parse_summary_date(dm.group(1))

    # Last 4 from card number pattern e.g. "4315XXXXXXXX5008"
    last4: str | None = None
    m = re.search(r"\d{4}[Xx*]{8}(\d{4})", text)
    if m:
        last4 = m.group(1)

    if total_due is None or due_date is None:
        return None
    return StatementSummary(
        total_due=total_due,
        min_due=min_due,
        due_date=due_date,
        statement_period=period,
        statement_date=statement_date,
        last4=last4,
    )


class IciciCCPDFParser(BaseParser):
    bank_name = "ICICI Bank"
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
                return all(m in text for m in _ICICI_MARKERS)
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
            text = pdf.pages[0].extract_text() or ""
        return _extract_summary(text)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
