"""
HDFC Bank "Combined Email Statement" PDF parser (savings account transactions).

Monthly relationship-summary statement HDFC emails from
hdfcbanksmartstatement@hdfcbank.net — distinct from the per-card CC statement
(`hdfc_cc_pdf.py`) and the Net Banking TXT export (`hdfc_savings_txt.py`).
Bundles a Savings + Term Deposit summary into one PDF; this parser extracts
only the "Savings Account Details" transaction table.

Password: the HDFC Customer ID (NOT name+DOB like HDFC's other statement
types — confirmed against a real statement). Doesn't fit the name/DOB/last4
candidate_passwords() scheme, so it must be set as a per-holding password
override (statement_secrets) rather than derived.

Layout — parsed via extract_text(), not extract_table(): pdfplumber's grid
table detector collapses every transaction's multi-line narration into one
giant row with no usable row boundaries on this format.

  Savings Account Details
  Opening Balance : 1,80,822.28 Limit : 0.00
  Txn Date Narration Withdrawals Deposits Closing Balance
  03/11/2025 UPI-ROHAN VERMA-9812340001@ 0.00 90,000.00 2,70,822.28
  ptaxis-UTIB0000131-530727668985-NA
  Value Dt 03/11/2025 Ref 530727668985
  ...
  SUMMARY

A transaction line starts with DD/MM/YYYY and ends with exactly 3 trailing
Indian-format decimal amounts (withdrawals, deposits, closing balance) —
any line(s) after it that don't start a new date are narration continuation
(long UPI/NEFT narrations wrap across multiple lines).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

_DETECT_MARKERS = ("customer id", "savings account details")
_SECTION_START = "savings account details"
_SECTION_END = "summary"
_PAGE_FOOTER_RE = re.compile(r"^page \d+ of \d+$", re.IGNORECASE)
_PAGE_HEADER_MARKERS = (
    "customer id :",
    "account branch :",
    "account number :",
    "account type :",
    "statement from :",
    "txn date narration withdrawals",
    "opening balance :",
)

_TXN_LINE_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\s+"   # txn date
    r"(.+?)\s+"                   # narration (first line)
    r"([\d,]+\.\d{2})\s+"         # withdrawals
    r"([\d,]+\.\d{2})\s+"         # deposits
    r"([\d,]+\.\d{2})\s*$"        # closing balance
)


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d/%m/%Y").date()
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
    returns transactions from the "Savings Account Details" section only.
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
        if any(marker in lower for marker in _PAGE_HEADER_MARKERS):
            flush()
            current = None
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


class HdfcCombinedStatementPDFParser(BaseParser):
    bank_name = "HDFC Bank"
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                # Markers can land on different pages of the combined
                # statement — check across the whole document, not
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
