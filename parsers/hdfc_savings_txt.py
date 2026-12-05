"""
HDFC Bank savings account TXT statement parser.

HDFC Net Banking exports statements as a fixed-width-padded CSV with
a .txt extension. Format:

  <blank line>
  Date     ,Narration         ...,Value Dat,Debit Amount  ,Credit Amount ,Chq/Ref Number ,Closing Balance
  20/04/25 ,IMPS-...          ...,20/04/25 ,        0.00  ,        1.00  ,0000511015    ,   278629.40

Key differences from Axis CSV:
  - Date is DD/MM/YY (2-digit year)
  - Empty amount = 0.00, not blank
  - Field names have trailing spaces (strip before matching)
  - "Narration" column instead of "Particulars"

HDFC PDF statements are password-protected (DOB as DDMMYYYY).
PDF parsing is handled separately when a password is available.
"""

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from parsers.base import BaseParser, ParsedTxn

_HEADER_MARKERS = {"narration", "closing balance", "debit amount"}
_DATE_FORMATS = ["%d/%m/%y", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y"]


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


def _parse_row(row: dict) -> ParsedTxn | None:
    txn_date = _parse_date(row.get("Date"))
    if txn_date is None:
        return None

    description_raw = (row.get("Narration") or "").strip()
    if not description_raw:
        return None

    dr = _parse_amount(row.get("Debit Amount"))
    cr = _parse_amount(row.get("Credit Amount"))
    bal = _parse_amount(row.get("Closing Balance"))
    ref = (row.get("Chq/Ref Number") or "").strip() or None

    # HDFC puts 0.00 in the unused column; skip rows where both are zero
    if _is_zero(dr) and _is_zero(cr):
        return None

    if not _is_zero(cr) and _is_zero(dr):
        amount = cr  # type: ignore[assignment]
    elif not _is_zero(dr) and _is_zero(cr):
        amount = -dr  # type: ignore[operator]
    else:
        amount = (cr or Decimal(0)) - (dr or Decimal(0))

    return ParsedTxn(
        txn_date=txn_date,
        amount=amount,
        description_raw=description_raw,
        balance=bal,
        reference=ref,
    )


def _find_header_idx(lines: list[str]) -> int | None:
    for i, line in enumerate(lines):
        lower = line.lower()
        if all(m in lower for m in _HEADER_MARKERS):
            return i
    return None


class HdfcSavingsTXTParser(BaseParser):
    account_type = "savings_account"
    display_label = "HDFC Savings — Delimited (.txt/.csv)"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        # HDFC's "Delimited" download arrives as .txt, and can also land as .csv —
        # content markers (below) keep this distinct from Axis CSV / HDFC CC CSV.
        if file.suffix.lower() not in {".txt", ".csv"}:
            return False
        try:
            text = file.read_text(encoding="utf-8", errors="replace")[:2000].lower()
            return all(m in text for m in _HEADER_MARKERS)
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()

        header_idx = _find_header_idx(lines)
        if header_idx is None:
            return []

        # Strip field names — the header has fixed-width padding on each column
        field_names = [f.strip() for f in lines[header_idx].split(",")]

        # HDFC amounts use commas as thousands separators (e.g. "2,499.00", "1,23,456.00").
        # Without quoting, csv.DictReader treats these as extra field separators and
        # misaligns every column after the first amount ≥ 1,000.  Normalize the
        # *known numeric columns only*: a blanket digit-comma-digit replacement
        # also removes real CSV delimiters when adjacent numeric fields are not
        # padded, and mutates narration such as "EMI 1,000 cashback".
        row_re = re.compile(
            r"^\s*(?P<date>[^,]+),(?P<narration>.*?),(?P<value_date>\s*\d{2}/\d{2}/\d{2,4}\s*),"
            r"(?P<debit>\s*[\d,]+(?:\.\d+)?\s*),(?P<credit>\s*[\d,]+(?:\.\d+)?\s*),"
            r"(?P<reference>[^,]*),(?P<balance>\s*[\d,]+(?:\.\d+)?\s*)$"
        )

        def _strip_thousands(line: str) -> str:
            return re.sub(r'(\d),(\d)', r'\1\2', line)

        def _normalize_data_line(line: str) -> tuple[str, str | None]:
            match = row_re.match(line)
            if match is None:
                # Preserve compatibility with unusual legacy exports; normal
                # HDFC exports take the structured path above.
                return _strip_thousands(line), None
            groups = match.groupdict()
            # The narration in this re-joined line only needs to keep columns
            # aligned for csv.DictReader — drop internal commas (e.g. "EMI 1,000
            # cashback") so they aren't misread as delimiters. The exact text is
            # preserved separately via raw_narration and re-applied below.
            normalized = ",".join([
                groups["date"],
                groups["narration"].replace(",", ""),
                groups["value_date"],
                groups["debit"].replace(",", ""),
                groups["credit"].replace(",", ""),
                groups["reference"],
                groups["balance"].replace(",", ""),
            ])
            return normalized, groups["narration"].strip()

        raw_data_lines = lines[header_idx + 1:]
        normalized_rows = [_normalize_data_line(line) for line in raw_data_lines]
        data_lines = [line for line, _ in normalized_rows]
        reader = csv.DictReader(io.StringIO("\n".join(data_lines)), fieldnames=field_names)

        txns: list[ParsedTxn] = []
        for (_, raw_narration), row in zip(normalized_rows, reader):
            txn = _parse_row(row)
            if txn is None:
                continue
            if raw_narration is not None:
                txn.description_raw = raw_narration
            txns.append(txn)
        return txns
