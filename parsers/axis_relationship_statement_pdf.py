"""
Axis Bank "Interactive One Glance Statement" PDF parser (Burgundy relationship
statement — savings account transactions).

Monthly relationship-summary statement Axis emails from
statements@axis.bank.in / statements@axisbank.com — a multi-page wealth
summary covering Savings + Deposits + Credit Cards, not a dedicated savings
statement, so it's distinct from `axis_savings.py` (different table header:
"Date" not "Tran Date" — no detect() collision).

Password: same name+DOB scheme already used for Axis elsewhere
(candidate_passwords("axis", ...)) — confirmed against a real statement, no
new password logic needed.

Layout — parsed via extract_text(), not extract_table(): pdfplumber's grid
table detector never finds row boundaries for this transaction list (no
visible cell borders in the source PDF for this section).

  Statement for account no. XXXXXXXXXXX0129 for the period from ...
  Date Transaction details Chq no. Withdrawal Deposits Balance
  Opening Balance 11,98,527.22
  01-05-2026 ACH-DR-GROWW-00007EW65BDRN3UJYD26 1,000.00 0.00 11,97,527.22
  1201160186-UTIB7
  ...
  Closing Balance 8,63,275.94

A transaction line starts with DD-MM-YYYY and ends with exactly 3 trailing
Indian-format decimal amounts (withdrawal, deposit, balance) — any line(s)
after it that don't start a new date are narration continuation (long
UPI/IMPS/ACH narrations wrap across multiple lines).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

_DETECT_MARKERS = ("relationship statement for the period", "statement for account no.")
_SECTION_START = "statement for account no."
_SECTION_END = "closing balance"
_PAGE_FOOTER_RE = re.compile(r"^page \d+ of \d+$", re.IGNORECASE)
_PAGE_HEADER_RE = re.compile(
    r"^(?:date\s+transaction details\s+chq\.?\s*no\.?\s+withdrawal\s+deposits\s+balance|"
    r"opening balance\b|scheme name:)",
    re.IGNORECASE,
)

_TXN_LINE_RE = re.compile(
    r"^(\d{2}-\d{2}-\d{4})\s+"   # txn date
    r"(.+?)\s+"                   # narration (first line)
    r"([\d,]+\.\d{2})\s+"         # withdrawal
    r"([\d,]+\.\d{2})\s+"         # deposit
    r"([\d,]+\.\d{2})\s*$"        # balance
)


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d-%m-%Y").date()
    except ValueError:
        return None


def _parse_amount(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _extract_transactions(lines: list[str]) -> list[ParsedTxn]:
    """
    Pure line-processing core (no file I/O) — parses already-extracted text
    lines spanning the whole document (all pages concatenated, in order) and
    returns transactions from the savings account section only (stops at the
    first "Closing Balance" line, before the Deposits/Credit Cards sections).
    """
    txns: list[ParsedTxn] = []
    in_section = False
    current: dict | None = None

    def flush() -> None:
        if current is None:
            return
        desc = " ".join(current["narration_parts"]).strip()
        if not desc:
            return
        debit = current["debit"]
        credit = current["credit"]
        if debit == 0 and credit == 0:
            return
        if credit and not debit:
            amount = credit
        elif debit and not credit:
            amount = -debit
        else:
            amount = credit - debit
        txns.append(ParsedTxn(
            txn_date=current["date"],
            amount=amount,
            description_raw=desc,
            balance=current["balance"],
            reference=extract_reference_value(desc),
        ))

    for raw_line in lines:
        stripped = raw_line.strip()
        lower = stripped.lower()

        if _SECTION_START in lower:
            in_section = True
            continue
        if not in_section:
            continue
        if lower.startswith(_SECTION_END):
            flush()
            current = None
            in_section = False
            continue
        if not stripped or _PAGE_FOOTER_RE.match(stripped):
            continue
        # The relationship statement repeats its table header and opening
        # balance on each page.  They are not narration continuations for the
        # row before the page break.
        if _PAGE_HEADER_RE.match(stripped):
            continue

        m = _TXN_LINE_RE.match(stripped)
        if m:
            flush()
            txn_date = _parse_date(m.group(1))
            if txn_date is None:
                current = None
                continue
            current = {
                "date": txn_date,
                "narration_parts": [m.group(2).strip()],
                "debit": _parse_amount(m.group(3)) or Decimal(0),
                "credit": _parse_amount(m.group(4)) or Decimal(0),
                "balance": _parse_amount(m.group(5)),
            }
        elif current is not None:
            current["narration_parts"].append(stripped)

    flush()
    return txns


class AxisRelationshipStatementPDFParser(BaseParser):
    bank_name = "Axis Bank"
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                # Markers can land on different pages (e.g. "Relationship
                # statement" on page 1, "Statement for account no." on the
                # savings page) — check across the whole document, not
                # page-by-page.
                text = "\n".join(page.extract_text() or "" for page in pdf.pages).lower()
                return all(m in text for m in _DETECT_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or ""
        lines: list[str] = []
        with pdfplumber.open(file, password=pw) as pdf:
            for page in pdf.pages:
                lines.extend((page.extract_text() or "").splitlines())
        return _extract_transactions(lines)
