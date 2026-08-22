"""
Tests for the Axis Bank savings CSV parser.

Unit tests use inline string fixtures (no files needed).
The golden-file test requires a real statement dropped at:
  tests/parsers/fixtures/axis_savings_sample.csv
  tests/parsers/fixtures/axis_savings_csv_expected.json   (generate with scripts/generate_fixture.py)
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from textwrap import dedent

import pytest

from parsers.axis_savings_csv import AxisSavingsCSVParser, _parse_amount, _parse_date, _parse_row

# ── Shared fixtures ───────────────────────────────────────────────────────────

_METADATA = dedent("""\
    Name :- TEST USER
    Joint Holder :- -
    123 TEST STREET
    DELHI-110001
    Currency :- INR
    Customer ID :- 999999999
    IFSC Code :- UTIB0000131
    MICR Code :- 110211019
    Nominee Registered :- Y
    Registered Mobile No :- XXXXXX0000
    Registered Email ID :- testXXXXr@gmail.com
    PAN :- XXXXX9999X
    CKYC NUMBER :- XXXXXXXXXX9999

    Statement of Account No - XXXXXXXXXXXXXXXXX for the period (From : 01-04-2026 To : 28-05-2026)

""")

_CSV_HEADER = "Tran Date,CHQNO,PARTICULARS,DR,CR,BAL,SOL\n"

_SAMPLE_ROWS = (
    "01-04-2026,-,ACH-DR-Groww-0000JT4J5WAAS8AIYI-UTIB7,             50000.00, ,          1098881.79,131\n"
    "01-04-2026,-,ACH-DR-Groww-0000Z77WU6RB5WV8B2-UTIB7,              5000.00, ,          1093881.79,131\n"
    "02-04-2026,-,SALARY CREDIT EMPLOYER XYZ, ,           100000.00,          1193881.79,131\n"
    "03-04-2026,CHQ001,CHEQUE PAYMENT,              2000.00, ,          1191881.79,131\n"
)

_FULL_CSV = _METADATA + _CSV_HEADER + _SAMPLE_ROWS


def _write_csv(tmp_path: Path, content: str) -> Path:
    f = tmp_path / "statement.csv"
    f.write_text(content)
    return f


# ── Unit tests: helpers ───────────────────────────────────────────────────────

class TestParseDate:
    def test_dd_mm_yyyy(self):       assert _parse_date("01-04-2026") == date(2026, 4, 1)
    def test_dd_slash_mm_yyyy(self): assert _parse_date("01/04/2026") == date(2026, 4, 1)
    def test_none_on_blank(self):    assert _parse_date("") is None
    def test_none_on_none(self):     assert _parse_date(None) is None


class TestParseAmount:
    def test_leading_spaces(self):   assert _parse_amount("             50000.00") == Decimal("50000.00")
    def test_plain(self):            assert _parse_amount("100000.00") == Decimal("100000.00")
    def test_space_only(self):       assert _parse_amount(" ") is None
    def test_none(self):             assert _parse_amount(None) is None
    def test_strips_commas(self):    assert _parse_amount("1,00,000.00") == Decimal("100000.00")


class TestParseRow:
    def _row(self, dr="", cr="", particulars="SALARY", date_="01-04-2026", bal="", chqno="-"):
        return {"Tran Date": date_, "CHQNO": chqno, "PARTICULARS": particulars,
                "DR": dr, "CR": cr, "BAL": bal, "SOL": "131"}

    def test_debit_is_negative(self):
        txn = _parse_row(self._row(dr="             50000.00", cr=" "))
        assert txn is not None
        assert txn.amount == Decimal("-50000.00")

    def test_credit_is_positive(self):
        txn = _parse_row(self._row(dr=" ", cr="           100000.00"))
        assert txn is not None
        assert txn.amount == Decimal("100000.00")

    def test_balance_parsed(self):
        txn = _parse_row(self._row(cr="100000.00", bal="          1193881.79"))
        assert txn.balance == Decimal("1193881.79")

    def test_chqno_hyphen_becomes_none(self):
        txn = _parse_row(self._row(cr="1000.00", chqno="-"))
        assert txn.reference is None

    def test_real_chqno_preserved(self):
        txn = _parse_row(self._row(cr="1000.00", chqno="CHQ001"))
        assert txn.reference == "CHQ001"

    def test_none_on_missing_date(self):
        assert _parse_row(self._row(date_="", cr="1000.00")) is None

    def test_none_on_missing_description(self):
        assert _parse_row(self._row(particulars="", cr="1000.00")) is None

    def test_none_when_both_dr_cr_empty(self):
        assert _parse_row(self._row(dr=" ", cr=" ")) is None

    def test_description_verbatim(self):
        txn = _parse_row(self._row(cr="100.00", particulars="ACH-DR-Groww-0000JT4J5WAAS8AIYI-UTIB7"))
        assert txn.description_raw == "ACH-DR-Groww-0000JT4J5WAAS8AIYI-UTIB7"


# ── Parser: detect ────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_axis_csv(self, tmp_path):
        f = _write_csv(tmp_path, _FULL_CSV)
        assert AxisSavingsCSVParser.detect(f) is True

    def test_false_for_non_csv_extension(self, tmp_path):
        f = tmp_path / "statement.pdf"
        f.write_text(_FULL_CSV)
        assert AxisSavingsCSVParser.detect(f) is False

    def test_false_for_non_axis_csv(self, tmp_path):
        # Different bank CSV — no UTIB
        f = _write_csv(tmp_path, "IFSC Code :- HDFC0001234\nTran Date,Amount\n01-04-2026,100\n")
        assert AxisSavingsCSVParser.detect(f) is False

    def test_false_on_exception(self, tmp_path):
        assert AxisSavingsCSVParser.detect(tmp_path / "nonexistent.csv") is False


# ── Parser: parse ─────────────────────────────────────────────────────────────

class TestParse:
    def _parse(self, content: str, tmp_path: Path):
        return AxisSavingsCSVParser().parse(_write_csv(tmp_path, content))

    def test_count(self, tmp_path):
        assert len(self._parse(_FULL_CSV, tmp_path)) == 4

    def test_debit_negative(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        groww = next(t for t in txns if "Groww" in t.description_raw and t.amount == Decimal("-50000.00"))
        assert groww is not None

    def test_credit_positive(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        salary = next(t for t in txns if "SALARY" in t.description_raw)
        assert salary.amount == Decimal("100000.00")

    def test_date_parsing(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        assert txns[0].txn_date == date(2026, 4, 1)

    def test_balance(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        assert txns[0].balance == Decimal("1098881.79")

    def test_description_verbatim(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        assert txns[0].description_raw == "ACH-DR-Groww-0000JT4J5WAAS8AIYI-UTIB7"

    def test_multiple_transactions_same_date(self, tmp_path):
        txns = self._parse(_FULL_CSV, tmp_path)
        april1 = [t for t in txns if t.txn_date == date(2026, 4, 1)]
        assert len(april1) == 2

    def test_no_header_returns_empty(self, tmp_path):
        txns = self._parse("Name :- TEST\nNo CSV header here\n", tmp_path)
        assert txns == []

    def test_skips_blank_rows(self, tmp_path):
        csv_with_blanks = _METADATA + _CSV_HEADER + "\n" + _SAMPLE_ROWS
        txns = self._parse(csv_with_blanks, tmp_path)
        assert len(txns) == 4

    def test_real_axis_format_from_sample(self, tmp_path):
        """Verify the exact row format from the actual export."""
        content = (
            _METADATA
            + _CSV_HEADER
            + "01-04-2026,-,ACH-DR-Groww-0000JT4J5WAAS8AIYI260901320352-UTIB7,             50000.00, ,          1098881.79,131\n"
        )
        txns = self._parse(content, tmp_path)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("-50000.00")
        assert txns[0].balance == Decimal("1098881.79")
        assert txns[0].txn_date == date(2026, 4, 1)


# ── Golden-file test (requires real statement in fixtures/) ───────────────────

_FIXTURE_CSV  = Path(__file__).parent / "fixtures" / "axis_savings_sample.csv"
_FIXTURE_JSON = Path(__file__).parent / "fixtures" / "axis_savings_csv_expected.json"


@pytest.mark.skipif(
    not _FIXTURE_CSV.exists(),
    reason="No fixture CSV — drop real statement at tests/parsers/fixtures/axis_savings_sample.csv "
           "then run: python scripts/generate_fixture.py tests/parsers/fixtures/axis_savings_sample.csv",
)
def test_golden_file():
    txns = AxisSavingsCSVParser().parse(_FIXTURE_CSV)
    assert len(txns) > 0, "Parser returned no transactions from fixture"

    if _FIXTURE_JSON.exists():
        expected = json.loads(_FIXTURE_JSON.read_text())["transactions"]
        assert len(txns) == len(expected), f"Expected {len(expected)} txns, got {len(txns)}"
        for actual, exp in zip(
            sorted(txns, key=lambda t: (t.txn_date, str(t.amount))),
            sorted(expected, key=lambda t: (t["txn_date"], t["amount"])),
        ):
            assert str(actual.txn_date) == exp["txn_date"]
            assert actual.amount == Decimal(exp["amount"])
            assert actual.description_raw == exp["description_raw"]
