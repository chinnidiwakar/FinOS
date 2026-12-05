"""
HDFC Bank savings TEXT statement parser (fixed-width print format) tests.

Synthetic inline fixtures mirror the real format (metadata block, dash-column
grid, wrapped narrations, SUMMARY footer). Real statements stay in sensdata/
and are never committed.
"""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from parsers.hdfc_savings_text import HdfcSavingsTextParser

_DASH = (
    "--------  ----------------------------------------  ----------------  "
    "--------  ------------------  ------------------  ------------------"
)
_HEADER = (
    "Date      Narration                                 Chq./Ref.No.      "
    "Value Dt  Withdrawal Amt.     Deposit Amt.      Closing Balance"
)

# Delimited-format header (the *other* HDFC download) — must never match.
_DELIMITED_SAMPLE = (
    "  Date     ,Narration                                                                                                                "
    ",Value Dat,Debit Amount       ,Credit Amount      ,Chq/Ref Number   ,Closing Balance\n"
    " 01/12/26  ,UPI-TEST-1234                                                                                                           "
    ",01/12/26 ,          0.00     ,      1000.00     ,0000123             ,    99000.00  \n"
)


def _columns() -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"-+", _DASH)]


def _pad(field: str, width: int, right: bool = False) -> str:
    f = field[:width]
    return f.rjust(width) if right else f.ljust(width)


def _line(fields: list[str]) -> str:
    parts = []
    for (start, end), f in zip(_columns(), fields):
        parts.append(_pad(f, end - start, right=(start > 0 and f and f.replace(",", "").replace(".", "").isdigit())))
    return "  ".join(parts)


def _row(*, date_: str, narration: str, ref: str, value: str,
         dr: str = "", cr: str = "", bal: str = "") -> str:
    return _line([date_, narration, ref, value, dr, cr, bal])


def _text_statement(rows: list[str]) -> str:
    lines = [
        "",
        "HDFC BANK Ltd.  Page No .: 1  Statement of accounts",
        "",
        "MR. TEST USER            Account No : 50100162116816   PRIME",
        "",
        _DASH,
        _HEADER,
        _DASH,
        "",
    ]
    lines += rows
    lines += [
        "",
        "********  ****************************************  ****************  "
        "********  ******************  ******************  ******************",
        "",
        "         STATEMENT SUMMARY  :- ",
        "           Opening Balance                Debits          Credits         Closing Bal",
        "",
        "              Generated On: 06-Dec-2026",
        "---  End Of Statement ---",
    ]
    return "\n".join(lines)


def _write(tmp_path: Path, content: str, name: str = "statement.txt") -> Path:
    f = tmp_path / name
    f.write_text(content)
    return f


def _parse(content: str, tmp_path: Path, name: str = "statement.txt"):
    return HdfcSavingsTextParser().parse(_write(tmp_path, content, name))


_SAMPLE_ROWS = [
    _row(
        date_="01/12/26", narration="UPI-CHINNI DIWAKAR-*****IDCB@AXL-DCBL000",
        ref="0000927191708126", value="01/12/26", cr="19,200.00", bal="148,007.66",
    ),
    "          0023-927191708126-TRAVEL MONEY" + " " * 80,
    _row(
        date_="01/12/26", narration="UPI-BALLA SUMANTH-******1756@YBL-SBIN00",
        ref="0000805471541991", value="01/12/26", dr="108.00", bal="147,899.66",
    ),
    "          21423-805471541991-PAYMENT FROM PHONE" + " " * 80,
]


# ── detect ──────────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_text_format(self, tmp_path):
        assert HdfcSavingsTextParser.detect(_write(tmp_path, _text_statement(_SAMPLE_ROWS))) is True

    def test_false_for_delimited_format(self, tmp_path):
        assert HdfcSavingsTextParser.detect(_write(tmp_path, _DELIMITED_SAMPLE)) is False

    def test_false_for_csv_extension(self, tmp_path):
        assert HdfcSavingsTextParser.detect(
            _write(tmp_path, _text_statement(_SAMPLE_ROWS), name="statement.csv")
        ) is False

    def test_false_for_pdf_extension(self, tmp_path):
        assert HdfcSavingsTextParser.detect(
            _write(tmp_path, _text_statement(_SAMPLE_ROWS), name="statement.pdf")
        ) is False


# ── parse ───────────────────────────────────────────────────────────────────

class TestParse:
    def test_two_rows_parsed(self, tmp_path):
        txns = _parse(_text_statement(_SAMPLE_ROWS), tmp_path)
        assert len(txns) == 2

    def test_deposit_positive_with_commas(self, tmp_path):
        txns = _parse(_text_statement(_SAMPLE_ROWS), tmp_path)
        travel = txns[0]
        assert travel.txn_date == date(2026, 12, 1)
        assert travel.amount == Decimal("19200.00")
        assert travel.balance == Decimal("148007.66")
        assert travel.reference == "0000927191708126"

    def test_withdrawal_negative(self, tmp_path):
        txns = _parse(_text_statement(_SAMPLE_ROWS), tmp_path)
        phone = txns[1]
        assert phone.amount == Decimal("-108.00")

    def test_wrapped_narration_joins_directly(self, tmp_path):
        txns = _parse(_text_statement(_SAMPLE_ROWS), tmp_path)
        assert txns[0].description_raw == (
            "UPI-CHINNI DIWAKAR-*****IDCB@AXL-DCBL0000023-927191708126-TRAVEL MONEY"
        )
        assert txns[1].description_raw == (
            "UPI-BALLA SUMANTH-******1756@YBL-SBIN0021423-805471541991-PAYMENT FROM PHONE"
        )

    def test_summary_footer_skipped(self, tmp_path):
        # the STATEMENT SUMMARY + End Of Statement lines must not produce rows
        assert len(_parse(_text_statement(_SAMPLE_ROWS), tmp_path)) == 2

    def test_no_dash_grid_returns_empty(self, tmp_path):
        assert _parse("Date Narration\n01/12/26  something\n", tmp_path) == []

    def test_value_date_captured_in_extra(self, tmp_path):
        rows = [
            _row(date_="03/12/26", narration="UPI-SALARY", ref="1", value="04/12/26",
                 cr="84,800.00", bal="101,041.56"),
        ]
        txns = _parse(_text_statement(rows), tmp_path)
        assert txns[0].extra.get("value_date") == "2026-12-04"
