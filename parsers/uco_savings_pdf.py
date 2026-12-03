"""
UCO Bank savings account PDF statement parser.

UCO Bank does not password-protect its statements.

Layout quirk: the statement is a single-column text flow where each
transaction row is spread across multiple lines:
  [0–2 pre-date lines]  reference code / description (PDF column wrapping)
  DD-Mon-YYYY [optional inline description] AMOUNT BALANCE
  [0–1 post-date lines]  name fragment or HH:MM:SS timestamp suffix

All non-date lines between two consecutive date lines are accumulated as
the description prefix for the NEXT date line. The inline tokens (everything
between the date and the final two numeric tokens) are appended as a suffix.

Sign is derived from the balance delta (credit → positive, debit → negative).
Date format: DD-Mon-YYYY (e.g. 01-Apr-2025).
"""

import re
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

_DATE_FMT = "%d-%b-%Y"
_DATE_LINE_RE = re.compile(r"^(\d{2}-[A-Z][a-z]{2}-\d{4})\s*(.*?)\s*$")
_NUM_RE = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
_BALANCE_SKIP_RE = re.compile(r"(closing|opening)\s+balance", re.I)
_UCO_MARKER = "ucba0"  # unique prefix in UCO Bank IFSC codes (UCBA0xxxxxx)


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), _DATE_FMT).date()
    except ValueError:
        return None


def _parse_decimal(s: str) -> Decimal | None:
    try:
        return Decimal(s.strip().replace(",", ""))
    except InvalidOperation:
        return None


def _split_date_line(line: str) -> tuple[str, str, str, str] | None:
    """
    Parse a transaction date line into (date_str, inline_desc, amount_str, balance_str).

    Date line format:  DD-Mon-YYYY [description tokens] AMOUNT BALANCE
    The last two purely-numeric tokens are taken as amount and balance.
    Returns None if fewer than two numeric tokens are found.
    """
    m = _DATE_LINE_RE.match(line)
    if not m:
        return None
    date_str = m.group(1)
    rest = m.group(2).strip()

    tokens = rest.split()
    if len(tokens) < 2:
        return None

    num_positions = [i for i, t in enumerate(tokens) if _NUM_RE.match(t)]
    if len(num_positions) < 2:
        return None

    bal_pos = num_positions[-1]
    amt_pos = num_positions[-2]
    skip = {amt_pos, bal_pos}

    inline_desc = " ".join(t for i, t in enumerate(tokens) if i not in skip).strip()
    return date_str, inline_desc, tokens[amt_pos], tokens[bal_pos]


class UcoBankSavingsPDFParser(BaseParser):
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file) as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return _UCO_MARKER in text
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        all_lines: list[str] = []
        with pdfplumber.open(file) as pdf:
            for page in pdf.pages:
                all_lines.extend((page.extract_text() or "").splitlines())

        # Opening balance anchors sign determination for the first transaction.
        prev_balance: Decimal | None = None
        for line in all_lines:
            m = re.search(r"Opening Balance\s+([\d,]+\.\d{2})", line, re.I)
            if m:
                prev_balance = _parse_decimal(m.group(1))
                break

        txns: list[ParsedTxn] = []
        pending: list[str] = []
        in_txn_section = False

        for raw in all_lines:
            line = raw.strip()
            if not line:
                continue

            if not in_txn_section:
                if _DATE_LINE_RE.match(line):
                    in_txn_section = True
                elif re.search(r"Opening Balance", line, re.I):
                    in_txn_section = True
                    continue
                else:
                    continue

            if _BALANCE_SKIP_RE.search(line):
                continue

            parsed = _split_date_line(line)
            if parsed is None:
                pending.append(line)
                continue

            date_str, inline_desc, amount_str, balance_str = parsed
            txn_date = _parse_date(date_str)
            if txn_date is None:
                pending.append(line)
                continue

            balance = _parse_decimal(balance_str)
            amount_raw = _parse_decimal(amount_str)
            if balance is None or amount_raw is None or amount_raw == 0:
                pending.clear()
                continue

            # Sign from balance delta; amount_raw is always positive in the PDF.
            amount = balance - prev_balance if prev_balance is not None else amount_raw

            desc_parts = [p for p in pending if p]
            if inline_desc:
                desc_parts.append(inline_desc)
            description_raw = "\n".join(desc_parts) if desc_parts else inline_desc

            reference = extract_reference_value(description_raw.replace("\n", " "))

            txns.append(ParsedTxn(
                txn_date=txn_date,
                amount=amount,
                description_raw=description_raw,
                balance=balance,
                reference=reference,
            ))

            prev_balance = balance
            pending.clear()

        return txns
