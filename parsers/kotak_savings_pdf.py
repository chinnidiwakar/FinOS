"""
Kotak Mahindra Bank savings account statement PDF parser.

Password scheme (verified against a real "Account Statement" PDF): same as
ICICI — first 4 letters of name (lowercase) + DOB in DDMM format.

Layout — parsed via extract_text(), not extract_table(): confirmed against a
real 9-page, full-year statement that pdfplumber's grid table detector only
finds a table on page 1 — pages 2+ return no table at all, silently dropping
every later transaction (caught in production: a 195-row real statement only
yielded 11 parsed rows). extract_text() has the opposite problem documented
below, which the line-anchored approach here works around.

  # Date Description Chq/Ref. No. Withdrawal (Dr.) Deposit (Cr.) Balance
  - - Opening Balance - - - 5,002.70
  1 08 Apr 2025 UPI/SATYAM PAL/546434637293/Paid via UPI-509890015968 70.00 4,932.70
  SuperM
  ...
  Account Summary :-
  Particulars Opening Balance Closing Balance
  Savings Account (SA): 5,002.70 9,897.60

Each transaction line starts with "<row#> <DD Mon YYYY> " and ends with
exactly ONE trailing amount before the balance (pdfplumber's plain-text
extraction drops the empty Withdrawal/Deposit cell, so there's no separate
debit/credit column to read) — direction (DR/CR) is inferred from the
running-balance delta instead, seeded from the statement's own "Opening
Balance". Continuation line(s) after a row (wrapped narration) carry no
leading row number and are joined into the same transaction's description.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

# KKBK is Kotak Mahindra Bank's IFSC prefix — present in every statement
# (the bank's own name doesn't appear on page 1, only on a later page's footer).
_IFSC_PREFIX = "kkbk"
_TXN_TABLE_MARKER = "chq/ref. no."

_ROW_START_RE = re.compile(r"^(\d+)\s(\d{2}\s\w{3}\s\d{4})\s", re.MULTILINE)
_NUM_RE = re.compile(r"[\d,]+\.\d{2}")
_NOISE_LINE_RE = re.compile(
    r"Statement Generated|Page \d+ of|^Account Statement|Savings Account Transactions"
    r"|^# Date Description|^Account No\.",
    re.IGNORECASE,
)
# Markers that start footer/summary content after the last real transaction —
# used to stop the final row's block from swallowing disclaimer text (which
# contains plenty of decimal-looking numbers, e.g. deposit insurance limits).
_BLOCK_END_RE = re.compile(r"Account Summary|End of Statement|Statement Generated on", re.IGNORECASE)
_SUMMARY_RE = re.compile(r"Savings Account \(SA\):\s*([\d,]+\.\d+)\s+([\d,]+\.\d+)", re.IGNORECASE)
_OPENING_ROW_RE = re.compile(r"Opening Balance\D*?([\d,]+\.\d{2})", re.IGNORECASE)
# The statement's own period end ("01 Apr 2025 - 31 Mar 2026") — the closing
# balance is as of THIS date, not the "Statement Generated on" timestamp
# (that's just when the PDF was downloaded, which can be months later).
_PERIOD_RE = re.compile(r"\d{2} \w{3} \d{4}\s*-\s*(\d{2} \w{3} \d{4})")


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d %b %Y").date()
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


def _account_summary(text: str) -> tuple[Decimal, Decimal] | None:
    """Return (opening, closing) from the statement's own summary block."""
    m = _SUMMARY_RE.search(text)
    if not m:
        return None
    opening, closing = _parse_amount(m.group(1)), _parse_amount(m.group(2))
    if opening is None or closing is None:
        return None
    return opening, closing


def _extract_transactions(text: str, opening_balance: Decimal) -> list[ParsedTxn]:
    """
    Pure line-processing core — parses already-extracted text (all pages
    concatenated, in order) into transactions, inferring DR/CR from the
    running balance delta against `opening_balance`.
    """
    raw_lines = text.split("\n")
    # Every page break reprints a 3-line header (customer name, "Account
    # No....", "Account Statement..."); the latter two are caught by
    # _NOISE_LINE_RE, but the bare name line isn't (it isn't known ahead of
    # time) — drop any line immediately followed by a recognized header
    # marker, since the name always leads it.
    lines = [
        line for i, line in enumerate(raw_lines)
        if not _NOISE_LINE_RE.search(line)
        and not (i + 1 < len(raw_lines) and re.match(r"^Account No\.", raw_lines[i + 1]))
    ]
    blob = "\n".join(lines)

    matches = list(_ROW_START_RE.finditer(blob))
    txns: list[ParsedTxn] = []
    prev_balance = opening_balance

    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(blob)
        block = blob[m.start():end]
        end_marker = _BLOCK_END_RE.search(block)
        if end_marker:
            block = block[: end_marker.start()]

        nums = _NUM_RE.findall(block)
        if len(nums) < 2:
            continue
        balance = _parse_amount(nums[-1])
        amount = _parse_amount(nums[-2])
        if balance is None or amount is None:
            continue

        desc = block[len(m.group(0)):]
        desc = _NUM_RE.sub("", desc)
        desc = re.sub(r"\s+", " ", desc).strip()
        if not desc:
            continue

        txn_date = _parse_date(m.group(2))
        if txn_date is None:
            continue

        if round(balance - prev_balance, 2) == round(amount, 2):
            signed = amount
        elif round(prev_balance - balance, 2) == round(amount, 2):
            signed = -amount
        else:
            # Balance doesn't reconcile against either sign (e.g. a gap in
            # our running total) — trust the statement's own balance delta.
            signed = balance - prev_balance

        txns.append(ParsedTxn(
            txn_date=txn_date,
            amount=signed,
            description_raw=desc,
            balance=balance,
            reference=extract_reference_value(desc),
        ))
        prev_balance = balance

    return txns


class KotakSavingsPDFParser(BaseParser):
    bank_name = "Kotak Mahindra Bank"
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return _IFSC_PREFIX in text and _TXN_TABLE_MARKER in text
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)

        summary = _account_summary(text)
        if summary is not None:
            opening = summary[0]
        else:
            m = _OPENING_ROW_RE.search(text)
            opening = _parse_amount(m.group(1)) if m else None
        if opening is None:
            return []

        return _extract_transactions(text, opening)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)

        summary = _account_summary(text)
        if summary is None:
            return None
        closing = summary[1]

        pm = _PERIOD_RE.search(text)
        as_of = None
        if pm:
            try:
                as_of = datetime.strptime(pm.group(1), "%d %b %Y").date()
            except ValueError:
                pass
        return closing, as_of or date.today()
