"""
YES BANK Credit Card PDF statement parser (Uni, Uni RuPay, and other YES BANK
Credit Card products sharing the same template).

Verified against real YES BANK Uni and Uni RuPay statements:
  - Page 1 header: "Credit Card Statement" + "YES BANK Uni" / "YES BANK Uni RuPay"
  - Card mask: "Statement for YES BANK Card Number 3561XXXXXXXX5236"
  - Transaction block: "Date Transaction Details Merchant Category Amount (Rs.)"
    to "------------------End of the Statement------------------"
  - Row format: "DD/MM/YYYY  <description + merchant category>  <amount>  Dr|Cr"
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary
from parsers.reference import extract_reference_value

_DETECT_MARKERS = ("yes bank", "credit card statement", "statement for yes bank card number")

_TXN_ROW_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\s+"   # DD/MM/YYYY
    r"(?:(.+?)\s+)?"              # optional description + merchant category
    r"([\d,]+\.\d{2})\s+"         # amount
    r"(Dr|Cr)\s*$"                # direction
)

_BLOCK_START = "date transaction details merchant category amount"
_BLOCK_END = "end of the statement"
_FOOTER_PREFIXES = ("sms \"help\"", "to +91", "email us at", "cin :", "page ")

_CARD_MASK_RE = re.compile(r"Statement for YES BANK Card Number\s+\d{4}[X*]+(\d{4})", re.IGNORECASE)
_PAYMENT_KEYWORDS = ("payment received", "bbps", "neft", "imps")


def extract_card_last4(file: Path, passwords: list[str] | None = None) -> str | None:
    """
    Unlock a YES BANK credit card statement PDF and extract the masked card's
    last 4 digits from Page 1. Used by email ingest to disambiguate when a
    person holds multiple YES BANK cards and the email subject omits last4.
    """
    if file.suffix.lower() != ".pdf":
        return None
    attempts: list[str] = list(passwords) if passwords else [""]
    for pw in attempts:
        try:
            with pdfplumber.open(file, password=pw or "") as pdf:
                if not pdf.pages:
                    return None
                p0 = pdf.pages[0].extract_text() or ""
            m = _CARD_MASK_RE.search(p0)
            return m.group(1) if m else None
        except Exception:
            continue
    return None


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def _parse_amount(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "").strip()
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _is_payment(description: str) -> bool:
    d = description.lower()
    return any(k in d for k in _PAYMENT_KEYWORDS)


def _parse_row(line: str, fallback_desc: str = "") -> ParsedTxn | None:
    from api.models.transactions import TxnType

    m = _TXN_ROW_RE.match(line)
    if not m:
        return None
    txn_date = _parse_date(m.group(1))
    description = " ".join((m.group(2) or fallback_desc).split())
    amount = _parse_amount(m.group(3))
    direction = m.group(4)
    if txn_date is None or amount is None or amount == 0 or not description:
        return None

    if direction == "Cr":
        signed = amount
        txn_type = TxnType.cc_payment if _is_payment(description) else TxnType.refund
    else:
        signed = -amount
        txn_type = TxnType.standard

    return ParsedTxn(
        txn_date=txn_date,
        amount=signed,
        description_raw=description,
        reference=extract_reference_value(description),
        extra={"txn_type": txn_type},
    )


def _extract_transactions(pages_text: list[str]) -> list[ParsedTxn]:
    txns: list[ParsedTxn] = []
    in_block = False
    pending_desc = ""
    for text in pages_text:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            lower = line.lower()

            if _BLOCK_START in lower:
                in_block = True
                pending_desc = ""
                continue
            if _BLOCK_END in lower:
                in_block = False
                pending_desc = ""
                break
            if not in_block:
                continue
            if any(lower.startswith(p) for p in _FOOTER_PREFIXES):
                continue

            txn = _parse_row(line, fallback_desc=pending_desc)
            if txn is not None:
                txns.append(txn)
                pending_desc = ""
            else:
                # Wrapped descriptions put the first line before the DD/MM/YYYY line
                # (e.g. "UPI Fuel Surcharge ... - Ref No: ...") and/or a trailing line after.
                pending_desc = f"{pending_desc} {line}".strip()
    return txns


def _extract_summary(pages_text: list[str]) -> StatementSummary | None:
    if not pages_text:
        return None
    p0 = pages_text[0]

    total_due = None
    m = re.search(
        r"Total Amount Due:[^\n]*\n(?:Payment & Credits Received[^\n]*\n)?\s*Rs\.\s*([\d,]+\.\d{2})",
        p0,
    )
    if m:
        total_due = _parse_amount(m.group(1))

    min_due = None
    m = re.search(r"Minimum Amount Due:[^\n]*\n\s*Rs\.\s*([\d,]+\.\d{2})", p0)
    if m:
        min_due = _parse_amount(m.group(1))

    statement_date = None
    m = re.search(r"Statement Date\s*:\s*(\d{2}/\d{2}/\d{4})", p0)
    if m:
        statement_date = _parse_date(m.group(1))

    due_date = None
    m = re.search(r"Payment Due Date:\s*(\d{2}/\d{2}/\d{4})", p0)
    if m:
        due_date = _parse_date(m.group(1))

    period = ""
    m = re.search(r"Statement Period:[^\n]*\n\s*(\d{2}/\d{2}/\d{4})\s+To\s+(\d{2}/\d{2}/\d{4})", p0)
    if m:
        period = f"{m.group(1)} to {m.group(2)}"

    last4 = ""
    m = _CARD_MASK_RE.search(p0)
    if m:
        last4 = m.group(1)

    if total_due is None or total_due == 0 or statement_date is None:
        return None

    return StatementSummary(
        statement_date=statement_date,
        due_date=due_date,
        total_due=total_due,
        min_due=min_due,
        statement_period=period,
        last4=last4,
    )


class YesBankCardPDFParser(BaseParser):
    name = "yes_bank_card_pdf"
    bank_name = "Yes Bank"
    account_type = "credit_card"
    display_label = "Yes Bank — Credit Card (Uni / Uni RuPay)"
    file_types = [".pdf"]

    def __init__(self, password: str | None = None) -> None:
        super().__init__(password=password)
        self.password = password

    def _pages_text(self, file: Path) -> list[str]:
        with pdfplumber.open(file, password=self.password or "") as pdf:
            return [page.extract_text() or "" for page in pdf.pages]

    @classmethod
    def detect(cls, file: Path, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                p0 = (pdf.pages[0].extract_text() or "").lower()
            return all(m in p0 for m in _DETECT_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        return _extract_transactions(self._pages_text(file))

    def statement_summary(self, file: Path) -> StatementSummary | None:
        return _extract_summary(self._pages_text(file))

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
