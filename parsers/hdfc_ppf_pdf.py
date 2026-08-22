"""
HDFC PPF statement PDF parser.

HDFC issues PPF account statements in the exact same "Statement of account"
table layout as a regular savings statement — Date | Narration | Chq./Ref.No. |
Value Dt | Withdrawal Amt. | Deposit Amt. | Closing Balance (7 columns) — the
only distinguishing marker is "Product : 1030 - PUBLIC PROVIDENT FUND" in the
header instead of a savings product code.

Unlike a savings statement, these rows are NOT fed into the transactions
ledger the way parsers/hdfc_savings_txt.py feeds a real savings account — a
PPF deposit here ("NB Subscription...") is just a transfer from the linked
savings account, which is already recorded as a transaction there; doing it
again on the PPF side would double up. Instead this is a holdings-snapshot
parser like cams_cas_pdf.py: each row's Closing Balance becomes a
holding_valuations point for the matching `ppf` holding, matched by
`metadata.account_number` (sync/ppf_statement_sync.py).

Non-data rows (header, "STATEMENT SUMMARY", footer) all fail date-parsing on
column 0 and are skipped without special-casing.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

_DATE_FMT = "%d/%m/%Y"
_ACCOUNT_NO_RE = re.compile(r"AccountNo\s*:?\s*(\d+)")
_N_COLS = 7


@dataclass
class ParsedPPFRow:
    txn_date: date
    narration: str
    withdrawal: Decimal | None
    deposit: Decimal | None
    closing_balance: Decimal


def _parse_date(s: str | None) -> date | None:
    s = (s or "").strip()
    try:
        return datetime.strptime(s, _DATE_FMT).date()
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


def _parse_row(row: list) -> ParsedPPFRow | None:
    if len(row) != _N_COLS:
        return None

    txn_date = _parse_date(row[0])
    if txn_date is None:
        return None

    closing_balance = _parse_amount(row[6])
    if closing_balance is None:
        return None

    return ParsedPPFRow(
        txn_date=txn_date,
        narration=(row[1] or "").strip(),
        withdrawal=_parse_amount(row[4]),
        deposit=_parse_amount(row[5]),
        closing_balance=closing_balance,
    )


def _extract_text(file: Path, password: str | None) -> str:
    with pdfplumber.open(file, password=password) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def detect(file: Path, *, password: str | None = None) -> bool:
    if file.suffix.lower() != ".pdf":
        return False
    try:
        # This PDF's text extraction collapses whitespace between words
        # (e.g. "HDFC BANK" -> "hdfcbank") — strip spaces on both sides.
        text = _extract_text(file, password).lower().replace(" ", "").replace("\n", "")
        return "hdfcbank" in text and "publicprovidentfund" in text
    except Exception:
        return False


def parse(file: Path, *, password: str | None = None) -> tuple[str | None, list[ParsedPPFRow]]:
    """Returns (account_no, rows) — rows sorted oldest to newest."""
    rows: list[ParsedPPFRow] = []

    with pdfplumber.open(file, password=password) as pdf:
        full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        m = _ACCOUNT_NO_RE.search(full_text.replace(" ", ""))
        account_no = m.group(1) if m else None

        for page in pdf.pages:
            for table in page.extract_tables():
                for row in table:
                    parsed = _parse_row(row)
                    if parsed is not None:
                        rows.append(parsed)

    rows.sort(key=lambda r: r.txn_date)
    return account_no, rows
