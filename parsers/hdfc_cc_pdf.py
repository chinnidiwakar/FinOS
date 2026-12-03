"""
HDFC Bank Credit Card PDF statement parser.

Password scheme (per bank email): first 4 letters of name on card (UPPERCASE)
+ DOB in DDMM format. Example: name "Rohan Verma", DOB 15-Mar → "ROHA1503".

Page structure (verified against hdfc_infinity.pdf sample):
  Page 1: header with card number "411234XXXXXX1234"
           Billing Period line: "Billing Period 16 Apr, 2026 - 15 May, 2026"
           Summary table: TOTAL AMOUNT DUE, MINIMUM DUE, DUE DATE
           "DATE & TIME  TRANSACTION DESCRIPTION  Base NeuCoins*  AMOUNT  PI"
           Transaction rows: "DD/MM/YYYY| HH:MM  <description>  [+ ] C <amount>"
  Pages 2-4: more transaction rows, same format

Sign convention (HDFC):
  Rows prefixed with "+ C <amount>" → credit/inflow → positive
  All other "C <amount>" rows → debit/outflow → negative
  A "+" immediately before the amount or "Cr" in the description = credit.

The description for a credit row is on the NEXT text line in the PDF (wrapped),
so we accumulate a pending row and attach the description once we see it.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary
from parsers.reference import extract_reference_value

_HDFC_MARKERS = {"hdfc bank credit card", "hdfc bank"}
_DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})\|")

# Transaction line: date|time  description  [+] C amount
# The "C" is a rupee-sign glyph that renders as "C" in pdfplumber text extraction.
_TXN_LINE_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\|\s*\d{2}:\d{2}\s+"  # date|time
    r"(.+?)\s+"                                    # description (greedy, trimmed after)
    r"(\+\s*)?C\s*([\d,]+(?:\.\d+)?)"            # [+] C amount
    r"\s*[lL]?\s*$"                               # optional PI indicator
)

_SUMMARY_DATE_FMTS = ["%d %b, %Y", "%d %B, %Y", "%d %b %Y"]
_CARD_RE = re.compile(r"(\d{6})[Xx*]{6}(\d{4})")

# The annual "Year End Statement & Summary" (sent once a year, covering the
# preceding 12 months) uses a completely different single-line layout from
# the regular monthly statement above — no time, dash-dated, DR/CR suffix
# instead of a "C" amount glyph:
#   04-Apr-2025 UPI-M/S.BANSAL CORPORATION PR 50.00 DR 411234XXXXXX3410
#   16-Apr-2025 ONLINE TRF - PYMT RECD - THANK YOU 17,520.00 CR 411234XXXXXX3410
# Previously unhandled — silently returned 0 transactions for a real statement
# with real history (see CLAUDE.md 2026-06-25 entry).
_YEAREND_LINE_RE = re.compile(
    r"^(\d{2}-[A-Za-z]{3}-\d{4})\s+"               # date
    r"(.+?)\s+"                                       # description
    r"([\d,]+\.\d{2})\s+"                             # amount
    r"(DR|CR)\s+"                                     # direction
    r"\d{6}[Xx*]{6}\d{4}\s*$"                         # card number
)
_YEAREND_PAYMENT_KEYWORDS = ("pymt recd", "payment received", "cc payment", "bppy")


def _parse_date(s: str) -> date | None:
    s = s.strip()
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


def _parse_date_yearend(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d-%b-%Y").date()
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
    s = s.strip().replace(",", "").lstrip("C").lstrip("`").lstrip("₹").strip()
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _extract_txns_from_text(text: str) -> list[ParsedTxn]:
    """
    HDFC layout:
      Debit:  DD/MM/YYYY| HH:MM  DESCRIPTION  C AMOUNT l
      Credit: DD/MM/YYYY| HH:MM  + C AMOUNT l
              DESCRIPTION LINE 1
              DESCRIPTION LINE 2 ...

    For credits the description is on the line(s) AFTER the amount line.
    """
    from api.models.transactions import TxnType

    # Single-line row: date|time  description  [+ ]C amount [l]
    # Note: "+ " immediately before "C" indicates a credit (bill payment or refund).
    # A "+ 60" / "- 510" in the Rewards column before "C" is NOT a credit sign.
    _single_re = re.compile(
        r"^(\d{2}/\d{2}/\d{4})\|\s*\d{2}:\d{2}\s+"
        r"(.+?)\s+"
        r"(?:(\+)\s*)?C\s*([\d,]+(?:\.\d+)?)\s*[lL]?\s*$"
    )
    # Wrapped credit row: date|time  + C amount [l] (description on following lines)
    _credit_re = re.compile(
        r"^(\d{2}/\d{2}/\d{4})\|\s*\d{2}:\d{2}\s+"
        r"\+\s*C\s*([\d,]+(?:\.\d+)?)\s*[lL]?\s*$"
    )
    _rewards_tail_re = re.compile(r"\s+[+-]\s*\d+\s*$")

    txns: list[ParsedTxn] = []
    lines = text.splitlines()
    i = 0

    while i < len(lines):
        line = lines[i].replace("(cid:1)", " ").replace("\x01", " ").strip()

        # Wrapped credit row: description on following lines
        cm = _credit_re.match(line)
        if cm:
            txn_date = _parse_date(cm.group(1))
            amount = _parse_amount(cm.group(2))
            i += 1
            if txn_date and amount and amount != 0:
                desc_parts: list[str] = []
                while i < len(lines):
                    nxt = lines[i].replace("(cid:1)", " ").replace("\x01", " ").strip()
                    if not nxt or _single_re.match(nxt) or _credit_re.match(nxt):
                        break
                    if "DATE & TIME" in nxt and "TRANSACTION" in nxt:
                        break
                    desc_parts.append(nxt)
                    i += 1
                desc = " ".join(desc_parts).strip() or "CC Payment"
                is_payment = any(k in desc.lower() for k in _YEAREND_PAYMENT_KEYWORDS)
                ref = extract_reference_value(desc.replace("\n", ""))
                txns.append(ParsedTxn(
                    txn_date=txn_date,
                    amount=amount,   # credit = positive
                    description_raw=desc,
                    reference=ref,
                    extra={"txn_type": TxnType.cc_payment if is_payment else TxnType.refund},
                ))
            continue

        # Single-line row (debit or credit with inline description)
        sm = _single_re.match(line)
        if sm:
            txn_date = _parse_date(sm.group(1))
            raw_desc = _rewards_tail_re.sub("", sm.group(2)).strip()
            desc = " ".join(raw_desc.split())
            is_credit = sm.group(3) == "+"
            amount = _parse_amount(sm.group(4))
            i += 1
            if txn_date and amount and amount != 0 and desc:
                ref = extract_reference_value(desc.replace("\n", ""))
                if is_credit:
                    is_payment = any(k in desc.lower() for k in _YEAREND_PAYMENT_KEYWORDS)
                    txn_type = TxnType.cc_payment if is_payment else TxnType.refund
                    signed = amount
                else:
                    txn_type = TxnType.standard
                    signed = -amount
                txns.append(ParsedTxn(
                    txn_date=txn_date,
                    amount=signed,
                    description_raw=desc,
                    reference=ref,
                    extra={"txn_type": txn_type},
                ))
            continue

        # Year End Statement & Summary row — single line, dash-dated, DR/CR suffix
        ym = _YEAREND_LINE_RE.match(line)
        if ym:
            txn_date = _parse_date_yearend(ym.group(1))
            desc = ym.group(2).strip()
            amount = _parse_amount(ym.group(3))
            direction = ym.group(4)
            i += 1
            if txn_date and amount and amount != 0 and desc:
                is_payment = any(k in desc.lower() for k in _YEAREND_PAYMENT_KEYWORDS)
                if direction == "CR":
                    txn_type = TxnType.cc_payment if is_payment else TxnType.refund
                else:
                    txn_type = TxnType.standard
                signed = amount if direction == "CR" else -amount
                ref = extract_reference_value(desc.replace("\n", ""))
                txns.append(ParsedTxn(
                    txn_date=txn_date,
                    amount=signed,
                    description_raw=desc,
                    reference=ref,
                    extra={"txn_type": txn_type},
                ))
            continue

        i += 1
    return txns


def _extract_summary(pages_text: list[str]) -> StatementSummary | None:
    p0 = pages_text[0]
    full = "\n".join(pages_text)

    # Total amount due: line "_ C34,884.00" — the amount after "_"
    total_due: Decimal | None = None
    m = re.search(r"_\s*C\s*([\d,]+(?:\.\d+)?)", p0)
    if m:
        total_due = _parse_amount(m.group(1))

    # Minimum due + due date: "C1,750.00 04 Jun, 2026"
    min_due: Decimal | None = None
    due_date: date | None = None
    m = re.search(r"C\s*([\d,]+(?:\.\d+)?)\s+(\d{2}\s+\w+,\s+\d{4})", p0)
    if m:
        min_due = _parse_amount(m.group(1))
        due_date = _parse_summary_date(m.group(2))

    # Billing period: "Billing Period 16 Apr, 2026 - 15 May, 2026"
    period = ""
    statement_date: date | None = None
    m = re.search(r"Billing Period\s+(\d{2}\s+\w+,\s+\d{4})\s*-\s*(\d{2}\s+\w+,\s+\d{4})", p0, re.IGNORECASE)
    if m:
        period = f"{m.group(1)} to {m.group(2)}"
        statement_date = _parse_summary_date(m.group(2))

    # Last4 from card number "411234XXXXXX3410"
    last4: str | None = None
    cm = _CARD_RE.search(full)
    if cm:
        last4 = cm.group(2)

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


class HdfcCCPDFParser(BaseParser):
    bank_name = "HDFC Bank"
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
                return any(m in text for m in _HDFC_MARKERS) and "credit card" in text
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or ""
        txns: list[ParsedTxn] = []
        with pdfplumber.open(file, password=pw) as pdf:
            for page in pdf.pages:
                text = page.extract_text(layout=True) or page.extract_text() or ""
                txns.extend(_extract_txns_from_text(text))
        return txns

    def statement_summary(self, file: Path) -> StatementSummary | None:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            pages_text = [p.extract_text() or "" for p in pdf.pages]
        return _extract_summary(pages_text)

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
