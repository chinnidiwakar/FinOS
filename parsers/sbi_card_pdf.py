"""
SBI Card credit-card PDF statement parser (PULSE, Cashback, and other SBI Card
products that share the same template).

Verified against real PULSE (Nov/Dec 2026) and Cashback (Dec 2026) statements:
all three use one layout, only the product name / summary numbers differ — so
this is a single parser, not one per product.

Page 1 layout (pdfplumber extract_text, not layout mode):

  GSTIN of SBI Card : ...        Stmt/Debit Note/Credit Note/Tax Invoice (ORIGINAL FOR RECIPIENT)
  CARDHOLDER NAME  Credit Card Number
  XXXX XXXX XXXX XX83                     <- mask reveals only the last TWO digits
  *Total Amount Due ( ` )
  3,062.00                                <- amount is on the NEXT line
  **Minimum Amount Due( ` )
  STMT No. : I26110479462
  CKYC No. : 00000000000000 200.00        <- min due ends this line
  Credit Limit( ` ) ...  Statement Date
  3,13,000.00 93,900.00 04 Nov 2026
  Available Credit Limit ( ` ) ... Payment Due Date
  3,08,806.45 93,900.00 24 Nov 2026       <- or "NO PAYMENT REQUIRED"
  ...
  Date Transaction Details Amount ( ` )
  for Statement Period: 05 Oct 26 to 04 Nov 26
  TRANSACTIONS FOR CARDHOLDER NAME
  07 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN (Pay in EMIs) 5,448.10 D
  09 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN 5,399.10 C
  ...
  Transactions highlighted in grey color, ... <- block footer

Transaction row:  "DD Mon YY  <description>  <amount>  C|D"
  C = credit (payment / refund / cashback)  -> positive
  D = debit (purchase)                      -> negative

Notes:
  * The transaction block is bounded by "for Statement Period:" and
    "Transactions highlighted in grey" — NOT by the "TRANSACTIONS FOR" heading,
    because Cashback statements list the cashback credit / payment rows BEFORE
    that heading.
  * The card mask (XXXX XXXX XXXX XX83) reveals only two digits, so this parser
    cannot supply a full last-4; statement_ingest falls back to the holding's
    metadata last4 for the bill's ••suffix.
  * "NO PAYMENT REQUIRED" / zero total due (a paid-off card) yields no bill.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary
from parsers.reference import extract_reference_value

# Markers unique to an SBI Card statement page 1 (the Schedule of Charges page
# also mentions "SBI Card", so detection is deliberately restricted to page 1
# and requires the card-number + total-amount-due fields too).
_DETECT_MARKERS = ("sbi card", "credit card number", "total amount due")

_TXN_ROW_RE = re.compile(
    r"^(\d{2})\s+([A-Za-z]{3})\s+(\d{2})\s+"      # DD Mon YY
    r"(.+?)\s+"                                      # description
    r"([\d,]+\.\d{2})\s+"                            # amount
    r"([CD])\s*$"                                    # direction
)

_BLOCK_START = "for statement period"
_BLOCK_END = "transactions highlighted in grey"
# Lines that end the transaction block even if the footer is on another page.
_BLOCK_HARD_STOP = (
    "savings and benefits section",
    "schedule of charges",
    "important messages",
)

_MONTHS = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
)}

_SUMMARY_DATE_FMTS = ["%d %b %Y", "%d %B %Y"]
_CARD_MASK_RE = re.compile(r"XXXX\s+XXXX\s+XXXX\s+XX(\d{2})")

_PAYMENT_KEYWORDS = ("payment received", "payment - thank you", "cc payment", "bppy")


def _parse_txn_date(day: str, mon: str, yy: str) -> date | None:
    month = _MONTHS.get(mon.lower())
    if month is None:
        return None
    try:
        return date(2000 + int(yy), month, int(day))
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


def _parse_amount(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "").strip("`").strip()
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _is_payment(description: str) -> bool:
    d = description.lower()
    return any(k in d for k in _PAYMENT_KEYWORDS)


def _parse_row(line: str) -> ParsedTxn | None:
    """Turn one "DD Mon YY  desc  amount  C|D" line into a ParsedTxn."""
    from api.models.transactions import TxnType

    m = _TXN_ROW_RE.match(line)
    if not m:
        return None
    txn_date = _parse_txn_date(m.group(1), m.group(2), m.group(3))
    description = " ".join(m.group(4).split())
    amount = _parse_amount(m.group(5))
    direction = m.group(6)
    if txn_date is None or amount is None or amount == 0 or not description:
        return None

    if direction == "C":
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


# Section headings that can appear *inside* the transaction block (Cashback
# statements print the cashback-credit rows first, then this heading, then the
# purchases) — they are never a wrapped continuation of the previous row.
_HEADING_RE = re.compile(r"^(TRANSACTIONS FOR|Date Transaction Details)", re.IGNORECASE)


def _extract_transactions(pages_text: list[str]) -> list[ParsedTxn]:
    txns: list[ParsedTxn] = []
    in_block = False
    for text in pages_text:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            lower = line.lower()

            if _BLOCK_START in lower:
                in_block = True
                continue
            if _BLOCK_END in lower:
                in_block = False
                continue
            if in_block and any(lower.startswith(h) for h in _BLOCK_HARD_STOP):
                in_block = False
                continue
            if not in_block:
                continue
            if _HEADING_RE.match(line):
                continue

            txn = _parse_row(line)
            if txn is not None:
                txns.append(txn)
            elif txns and not line[0].isdigit():
                # Wrapped continuation of the previous description. Only join
                # non-date lines so a stray header can never be appended.
                txns[-1].description_raw = f"{txns[-1].description_raw} {line}".strip()
    return txns


def _extract_summary(pages_text: list[str]) -> StatementSummary | None:
    if not pages_text:
        return None
    p0 = pages_text[0]

    # Total amount due — amount sits on the line after the label.
    total_due = None
    m = re.search(r"\*Total Amount Due[^\n]*\n\s*([\d,]+\.\d{2})", p0)
    if m:
        total_due = _parse_amount(m.group(1))

    # Minimum amount due — the block below the label ends with the amount on the
    # "CKYC No. : ... 200.00" line. Take the last amount before "Credit Limit".
    min_due = None
    block = re.search(r"\*\*Minimum Amount Due(.*?)Credit Limit", p0, re.DOTALL)
    if block:
        amounts = re.findall(r"[\d,]+\.\d{2}", block.group(1))
        if amounts:
            min_due = _parse_amount(amounts[-1])

    # Statement date: "Statement Date\n3,13,000.00 93,900.00 04 Nov 2026"
    statement_date = None
    m = re.search(r"Statement Date\s*\n[^\n]*?(\d{2}\s+[A-Za-z]{3}\s+\d{4})", p0)
    if m:
        statement_date = _parse_summary_date(m.group(1))

    # Payment due date — "NO PAYMENT REQUIRED" for a settled card.
    due_date = None
    no_payment = False
    m = re.search(r"Payment Due Date\s*\n(.*)", p0)
    if m:
        tail = m.group(1)
        if "no payment required" in tail.lower():
            no_payment = True
        else:
            dm = re.search(r"(\d{2}\s+[A-Za-z]{3}\s+\d{4})", tail)
            if dm:
                due_date = _parse_summary_date(dm.group(1))

    # "for Statement Period: 05 Oct 26 to 04 Nov 26"
    period = ""
    m = re.search(r"Statement Period:\s*(\d{2} [A-Za-z]{3} \d{2})\s+to\s+(\d{2} [A-Za-z]{3} \d{2})", p0)
    if m:
        period = f"{m.group(1)} to {m.group(2)}"

    # Full last-4 isn't printed (the mask reveals only two digits), so
    # statement_ingest fills the bill's ••suffix from the holding metadata.
    # A paid-off statement ("NO PAYMENT REQUIRED") has no bill, but its total
    # due (0.00) is real and must be written as a valuation — otherwise the card
    # keeps showing the previous month's stale balance forever.
    if not no_payment and (total_due is None or due_date is None):
        return None
    if no_payment and statement_date is None:
        return None

    return StatementSummary(
        total_due=total_due if total_due is not None else Decimal("0.00"),
        min_due=min_due,
        due_date=due_date,
        statement_period=period,
        statement_date=statement_date,
        # Full last-4 isn't printed; statement_ingest fills it from the holding.
        last4=None,
    )


class SbiCardPDFParser(BaseParser):
    bank_name = "SBI Card"
    account_type = "credit_card"
    display_label = "SBI Card — Credit Card (PULSE / Cashback)"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return all(m in text for m in _DETECT_MARKERS)
        except Exception:
            return False

    def _pages_text(self, file: Path) -> list[str]:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            return [p.extract_text() or "" for p in pdf.pages]

    def parse(self, file: Path) -> list[ParsedTxn]:
        return _extract_transactions(self._pages_text(file))

    def statement_summary(self, file: Path) -> StatementSummary | None:
        return _extract_summary(self._pages_text(file))

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
