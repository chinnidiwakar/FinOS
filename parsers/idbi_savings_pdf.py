"""
IDBI Bank Savings Account PDF statement parser.

Password: IDBI e-statements are locked with the 8-digit Customer ID (CIF).
That identifier isn't derivable from name/DOB — it's supplied by the email body /
holding metadata (`extras`), a per-holding password override set in
Settings -> Statement Unlock, or is learned and persisted after a first successful
unlock (see api/services/statement_password.py + api/services/email_ingest.py).

The detector is deliberately tolerant of IDBI's statement wording variants:
"Statement of Transaction …" (current) plus older layouts that only expose the
Date/Particulars/Withdrawals/Deposits/Balance transaction table.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn
from parsers.reference import extract_reference_value

_TXN_LINE_RE = re.compile(
    r"^(\d{1,2}[-/]\d{1,2}[-/]\d{4})\s+"
    r"(.+?)\s+"
    r"([\d,]+\.\d{2})\s+"
    r"([\d,]+\.\d{2})\s+"
    r"([\d,]+\.\d{2})\s*(Cr|Dr)?\s*$",
    re.I,
)
_CLOSING_RE = re.compile(
    r"Balance\s+as\s+on\s+(\d{1,2}[-/]\d{1,2}[-/]\d{4})\s+INR\s+([\d,]+\.\d{2})\s*(Cr|Dr)?",
    re.I,
)
_HEADER_RE = re.compile(
    r"^\s*(?:Value\s+)?Date\s+Particulars\b.*?\bWithdrawals\b.*?\bDeposits\b.*?\bBalance\b",
    re.I,
)


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").strip())


def _parse_date(s: str) -> date | None:
    cleaned = s.strip().replace("/", "-")
    for fmt in ("%d-%m-%Y", "%d-%m-%y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _signed_balance(amount: Decimal, marker: str | None) -> Decimal:
    """IDBI marks overdraft balances with ``Dr`` rather than a minus sign."""
    return -amount if (marker or "").lower() == "dr" else amount


def _extract_txns_from_lines(lines: list[str]) -> list[ParsedTxn]:
    txns: list[ParsedTxn] = []
    in_table = False
    current: dict | None = None

    def flush() -> None:
        if current is None:
            return
        desc = " ".join(current["parts"]).strip()
        if not desc or desc.upper().endswith(",B/F") or desc.upper() == "B/F":
            return
        w = current["withdrawals"]
        d = current["deposits"]
        if w == 0 and d == 0:
            return
        amount = d - w if (d and w) else (d if d > 0 else -w)
        txns.append(ParsedTxn(
            txn_date=current["date"],
            amount=amount,
            description_raw=desc,
            balance=current["balance"],
            reference=extract_reference_value(desc),
        ))

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        if _HEADER_RE.match(stripped):
            in_table = True
            continue
        if not in_table:
            continue
        if _CLOSING_RE.search(stripped) or stripped.lower().startswith("account related other information"):
            flush()
            current = None
            in_table = False
            continue

        m = _TXN_LINE_RE.match(stripped)
        if m:
            flush()
            dt = _parse_date(m.group(1))
            if dt is None:
                current = None
                continue
            try:
                w = _dec(m.group(3))
                d = _dec(m.group(4))
                bal = _signed_balance(_dec(m.group(5)), m.group(6))
            except InvalidOperation:
                current = None
                continue
            current = {
                "date": dt,
                "parts": [m.group(2).strip()],
                "withdrawals": w,
                "deposits": d,
                "balance": bal,
            }
        elif current is not None:
            current["parts"].append(stripped)

    flush()
    return txns


class IdbiSavingsPDFParser(BaseParser):
    bank_name = "IDBI Bank"
    account_type = "savings_account"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text(layout=True) or pdf.pages[0].extract_text() or "").lower()
                if not ("ibkl" in text or "idbi" in text):
                    return False
                if "statement of transaction" in text:
                    return True
                # Older/variant layouts: IDBI-branded account statement exposing
                # the transaction table columns without the exact intro phrase.
                return (
                    ("statement" in text or "account" in text)
                    and "particulars" in text
                    and "withdrawals" in text
                    and "deposits" in text
                    and "balance" in text
                )
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        return _extract_txns_from_lines(self._read_lines(file))

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        text = "\n".join(self._read_lines(file))
        for m in _CLOSING_RE.finditer(text):
            dt = _parse_date(m.group(1))
            if dt:
                return _signed_balance(_dec(m.group(2)), m.group(3)), dt
        return None

    def _read_lines(self, file: Path) -> list[str]:
        """Page-by-page text extraction that tolerates a page pdfminer can't
        decode (raises PdfminerException with an empty message, which otherwise
        aborts the whole annual statement)."""
        pw = self._password or ""
        all_lines: list[str] = []
        with pdfplumber.open(file, password=pw) as pdf:
            for page in pdf.pages:
                try:
                    text = page.extract_text(layout=True) or ""
                except Exception:
                    text = ""
                if not text:
                    try:
                        text = page.extract_text() or ""
                    except Exception:
                        text = ""
                if text:
                    all_lines.extend(text.splitlines())
        return all_lines
