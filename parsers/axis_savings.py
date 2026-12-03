"""
Axis Bank savings account statement parser.

Handles the standard Axis Net Banking PDF export format:
  Tran Date | Chq No | Particulars | Debit | Credit | Balance | Init.Br

Tested variants:
  - Separate Debit / Credit columns (most common)
  - Amount column with Dr./Cr. suffix (some older statements)

Detection uses the Axis Bank IFSC prefix (UTIB) — present in every
exported statement — plus the "Tran Date" table header.
"""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn

# ── Detection markers ────────────────────────────────────────────────────────

# UTIB is Axis Bank's IFSC prefix — present in every Axis statement.
# Using it (+ "tran date" from the table header) as a reliable fingerprint
# because real statements say "SALARY ACCOUNT" / "Statement of Axis Account",
# not "axis bank" or "savings account".
_AXIS_IFSC_PREFIX = "utib"
_TXN_TABLE_MARKER = "tran date"

# ── Column header normalisation ───────────────────────────────────────────────

def _norm(s: str) -> str:
    """Strip punctuation / whitespace from a header cell for fuzzy matching."""
    return re.sub(r"[\s.,/()\-]", "", (s or "").lower())


_DATE_HEADERS = {"trandate", "date", "transactiondate", "valuedate"}
_DESC_HEADERS = {"particulars", "description", "narration", "transactionremarks"}
_DEBIT_HEADERS = {"debit", "debitamount", "debitamountinr", "withdrawalamt", "withdrawalamount", "dr"}
_CREDIT_HEADERS = {"credit", "creditamount", "creditamountinr", "depositamt", "depositamount", "cr"}
_BALANCE_HEADERS = {"balance", "closingbalance", "balanceinr"}
_REF_HEADERS = {"chqrefno", "chqno", "refno", "referenceno", "chequeno", "instrumentid"}
_AMOUNT_HEADERS = {"amount"}   # single-column variant (signed or with Dr/Cr suffix)

# ── Date parsing ──────────────────────────────────────────────────────────────

_DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d/%b/%Y", "%d %b %Y", "%d-%b-%y"]


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    s = s.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# ── Amount parsing ────────────────────────────────────────────────────────────

_AMOUNT_RE = re.compile(r"^([\d,]+(?:\.\d+)?)\s*(Dr\.?|Cr\.?)?$", re.IGNORECASE)


def _parse_amount(s: str | None) -> Decimal | None:
    """Parse Indian-format amount string → Decimal, or None if blank/unparseable."""
    if not s:
        return None
    s = s.strip()
    if not s:
        return None
    m = _AMOUNT_RE.match(s)
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None


def _amount_sign(s: str | None) -> int:
    """Return +1 for Cr / +, -1 for Dr / -, 0 if not determinable."""
    if not s:
        return 0
    s = s.strip().lower()
    if s.startswith("cr") or s.startswith("+"):
        return 1
    if s.startswith("dr") or s.startswith("-"):
        return -1
    return 0


# ── Table header detection ────────────────────────────────────────────────────

def _find_header(table: list[list]) -> tuple[int | None, dict]:
    """
    Scan rows for a transaction header.
    Returns (header_row_index, col_map) where col_map maps role → column index.
    """
    for i, row in enumerate(table or []):
        if not row:
            continue
        normed = [_norm(cell) for cell in row]
        cm: dict[str, int] = {}
        for j, cell in enumerate(normed):
            if cell in _DATE_HEADERS and "date" not in cm:
                cm["date"] = j
            elif cell in _DESC_HEADERS and "desc" not in cm:
                cm["desc"] = j
            elif cell in _DEBIT_HEADERS and "debit" not in cm:
                cm["debit"] = j
            elif cell in _CREDIT_HEADERS and "credit" not in cm:
                cm["credit"] = j
            elif cell in _BALANCE_HEADERS and "balance" not in cm:
                cm["balance"] = j
            elif cell in _REF_HEADERS and "ref" not in cm:
                cm["ref"] = j
            elif cell in _AMOUNT_HEADERS and "amount" not in cm:
                cm["amount"] = j

        # Require at minimum: date + description + (debit+credit OR amount)
        if "date" in cm and "desc" in cm:
            if ("debit" in cm and "credit" in cm) or "amount" in cm:
                return i, cm
    return None, {}


# ── Row parsing ───────────────────────────────────────────────────────────────

def _parse_row(row: list, cm: dict) -> ParsedTxn | None:
    def get(key: str) -> str | None:
        idx = cm.get(key)
        if idx is None or idx >= len(row):
            return None
        v = str(row[idx] or "").strip()
        return v or None

    txn_date = _parse_date(get("date"))
    if txn_date is None:
        return None

    # pdfplumber splits long reference numbers across lines within a cell;
    # join without separator to reconstruct the original token.
    description_raw = (get("desc") or "").replace("\n", "").strip()
    if not description_raw:
        return None

    balance = _parse_amount(get("balance"))

    # Separate debit/credit columns (most common)
    if "debit" in cm and "credit" in cm:
        debit = _parse_amount(get("debit"))
        credit = _parse_amount(get("credit"))
        if debit is None and credit is None:
            return None
        if credit and (not debit or debit == 0):
            amount = credit
        elif debit and (not credit or credit == 0):
            amount = -debit
        else:
            amount = (credit or Decimal(0)) - (debit or Decimal(0))

    # Single amount column with Dr/Cr suffix
    elif "amount" in cm:
        raw_amount = get("amount") or ""
        m = _AMOUNT_RE.match(raw_amount)
        if not m:
            return None
        val = Decimal(m.group(1).replace(",", ""))
        sign = _amount_sign(raw_amount)
        amount = val if sign >= 0 else -val

    else:
        return None

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
        balance=balance,
        reference=get("ref"),
    )


# ── Parser ────────────────────────────────────────────────────────────────────

class AxisSavingsParser(BaseParser):
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file) as pdf:
                text = (pdf.pages[0].extract_text() or "").lower()
                return _AXIS_IFSC_PREFIX in text and _TXN_TABLE_MARKER in text
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        txns: list[ParsedTxn] = []
        # Axis PDFs only print the column header on page 1; subsequent pages
        # start directly with data rows. Carry the column map forward.
        active_cm: dict = {}
        with pdfplumber.open(file) as pdf:
            for page in pdf.pages:
                table = page.extract_table()
                if not table:
                    continue
                header_idx, cm = _find_header(table)
                if cm:
                    active_cm = cm
                    start = header_idx + 1
                elif active_cm:
                    start = 0   # headerless continuation page
                else:
                    continue    # no column map seen yet
                for row in table[start:]:
                    txn = _parse_row(row, active_cm)
                    if txn is not None:
                        txns.append(txn)
        return txns
