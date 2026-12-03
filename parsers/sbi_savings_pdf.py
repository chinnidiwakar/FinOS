"""
SBI Bank savings account PDF statement parser.

SBI encrypts statements with the account holder's name+DOB (DDMMYYYY).
Password convention: filename stem up to the first hyphen, e.g.
  "PRIYA20051993-25-26.pdf" → password "PRIYA20051993"

Table structure (7 columns per row):
  date | value_date | narration | chq_ref | debit | credit | balance

Narration may span multiple lines (newlines from PDF column wrapping).
Debit/credit cells contain amount strings or "-" when not applicable.

Sign: debit → negative, credit → positive.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

_DATE_FORMATS = ["%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%b-%Y"]
_SBI_MARKERS = {"state bank of india", "statement of account"}
_N_COLS = 7


def _derive_password(file: Path) -> str:
    """Fallback: derive password from filename stem (e.g. PRIYA20051993-25-26.pdf → PRIYA20051993)."""
    return file.stem.split("-")[0]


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
    if not s or s == "-":
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_row(row: list) -> ParsedTxn | None:
    if len(row) != _N_COLS:
        return None

    txn_date = _parse_date(row[0])
    if txn_date is None:
        return None

    description_raw = (row[2] or "").strip()
    if not description_raw:
        return None

    debit = _parse_amount(row[4])
    credit = _parse_amount(row[5])
    if debit is None and credit is None:
        return None

    amount = (credit or Decimal(0)) - (debit or Decimal(0))

    balance = _parse_amount(row[6])

    # Remove intra-token newlines (PDF column wrapping splits UTRs/RRNs)
    # before reference extraction; description_raw stored verbatim.
    reference = extract_reference_value(description_raw.replace("\n", ""))

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
        balance=balance,
        reference=reference,
    )


class SbiSavingsPDFParser(BaseParser):
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        pw = password or _derive_password(file)
        try:
            with pdfplumber.open(file, password=pw) as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return all(m in text for m in _SBI_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or _derive_password(file)
        txns: list[ParsedTxn] = []
        with pdfplumber.open(file, password=pw) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables():
                    for row in table:
                        txn = _parse_row(row)
                        if txn is not None:
                            txns.append(txn)
        return txns
