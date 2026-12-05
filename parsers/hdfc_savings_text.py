"""
HDFC Bank savings account TEXT statement parser (fixed-width print format).

HDFC Net Banking offers two savings downloads that both arrive as .txt:

  * Delimited — padded CSV (handled by parsers/hdfc_savings_txt.py)
  * Text      — human-readable fixed-width format (this parser)

Text format layout:

  HDFC BANK Ltd.    ...    Statement of accounts
  <account metadata block>
  --------  ----------------------------------------  ----------------  --------  ------------------  ------------------  ------------------
  Date      Narration                                 Chq./Ref.No.      Value Dt  Withdrawal Amt.     Deposit Amt.      Closing Balance
  --------  ----------------------------------------  ----------------  --------  ------------------  ------------------  ------------------
  01/12/26  UPI-CHINNI DIWAKAR-*****IDCB@AXL-DCBL000  0000927191708126  01/12/26                             19,200.00          148,007.66
            0023-927191708126-TRAVEL MONEY
  ...
  STATEMENT SUMMARY ... Opening Balance ... Closing Bal ...
  ---  End Of Statement ---

Quirks:
  * Column boundaries are derived from the dash separator line (robust to padding drift).
  * Long narrations wrap to continuation lines starting at the narration column;
    the continuation text joins DIRECTLY (no added space) — the fixed-width field
    preserves internal spaces and truncation happens mid-token, so
    "...DCBL000" + "0023-..." reconstructs "...DCBL0000023-...".
  * Amounts use Indian comma grouping (19,200.00 / 148,007.66) and are always
    positive in their column; withdrawals become negative.
  * Withdrawal vs Deposit columns are mutually exclusive per row.
"""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from parsers.base import BaseParser, ParsedTxn

_DETECT_MARKERS = {"statement of accounts", "withdrawal amt.", "deposit amt."}
_DATE_FORMATS = ["%d/%m/%y", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y"]

# A data row starts with a date in the first column.
_ROW_START_RE = re.compile(r"^\s*(\d{2}/\d{2}/\d{2,4})\s+")
# The separator line is a run of dash columns; its runs define the column grid.
_DASH_LINE_RE = re.compile(r"-{4,}")
# Footer blocks start at the statement summary (also matches the ******** rule).
_FOOTER_MARKERS = ("statement summary", "end of statement")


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
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _is_zero(v: Decimal | None) -> bool:
    return v is None or v == Decimal(0)


class HdfcSavingsTextParser(BaseParser):
    bank_name = "HDFC Bank"
    account_type = "savings_account"
    display_label = "HDFC Savings — Text (.txt)"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".txt":
            return False
        try:
            text = file.read_text(encoding="utf-8", errors="replace")[:3000].lower()
            return all(m in text for m in _DETECT_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()

        columns: list[tuple[int, int]] | None = None
        for line in lines:
            dashes = list(_DASH_LINE_RE.finditer(line))
            if len(dashes) >= 7 and not line.strip().replace("-", "").replace(" ", ""):
                columns = [(m.start(), m.end()) for m in dashes[:7]]
                break
        if columns is None:
            return []

        def cell(row_line: str, col: int) -> str:
            start, end = columns[col]
            return row_line[start:end].strip() if start < len(row_line) else ""

        txns: list[ParsedTxn] = []
        current: ParsedTxn | None = None

        for line in lines:
            stripped = line.strip()
            lower = stripped.lower()
            if any(lower.startswith(m) for m in _FOOTER_MARKERS):
                break
            if not stripped:
                continue
            # Separator rules (dashes / asterisks) between sections — never data.
            if re.fullmatch(r"[\s*\-]+", line):
                continue

            row_start = _ROW_START_RE.match(line)
            if row_start:
                if current is not None:
                    txns.append(current)
                    current = None

                txn_date = _parse_date(row_start.group(1))
                narration = cell(line, 1)
                value_date = _parse_date(cell(line, 3))
                withdrawal = _parse_amount(cell(line, 4))
                deposit = _parse_amount(cell(line, 5))
                reference = cell(line, 2) or None
                balance = _parse_amount(cell(line, 6))

                if txn_date is None or not narration or (_is_zero(withdrawal) and _is_zero(deposit)):
                    continue
                if not _is_zero(withdrawal) and _is_zero(deposit):
                    amount = -withdrawal  # type: ignore[operator]
                elif not _is_zero(deposit) and _is_zero(withdrawal):
                    amount = deposit  # type: ignore[assignment]
                else:
                    amount = (deposit or Decimal(0)) - (withdrawal or Decimal(0))

                # Value date differs from txn date on some rows (e.g. next-day
                # settlement) — keep it in extra for downstream consumers.
                current = ParsedTxn(
                    txn_date=txn_date,
                    amount=amount,
                    description_raw=narration,
                    balance=balance,
                    reference=reference,
                    extra={"value_date": value_date.isoformat()} if value_date else {},
                )
            elif current is not None:
                # Narration continuation line — joins directly (no separator).
                continuation = cell(line, 1)
                if continuation:
                    current.description_raw += continuation

        if current is not None:
            txns.append(current)
        return txns
