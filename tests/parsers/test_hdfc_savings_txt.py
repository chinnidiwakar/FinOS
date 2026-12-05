"""
Tests for the HDFC Bank savings TXT statement parser.

Unit tests use inline string fixtures.
Golden-file test requires real statement at:
  tests/parsers/fixtures/hdfc_savings_sample.txt
  tests/parsers/fixtures/hdfc_savings_sample_expected.json  (from generate_fixture.py)
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.hdfc_savings_txt import HdfcSavingsTXTParser, _parse_amount, _parse_date, _parse_row

# ── Sample data ───────────────────────────────────────────────────────────────

# Matches the exact HDFC TXT export format (fixed-width padded, comma-separated)
_HEADER = "  Date     ,Narration                                                                                                                ,Value Dat,Debit Amount       ,Credit Amount      ,Chq/Ref Number   ,Closing Balance"

_ROWS = [
    " 20/04/25  ,IMPS-511015965428-FEDERAL BANK-FDRL-XXXXXXXXXX1044-REMARKS                                                               ,20/04/25 ,           0.00     ,           1.00     ,0000511015965428       ,      278629.40  ",
    " 22/04/25  ,QUARTERLY INTEREST CREDIT 50300742122261                                                                                 ,22/04/25 ,           0.00     ,        3452.00     ,3304220250422769       ,      282081.40  ",
    " 19/05/25  ,UPI-PRIYA-9812340004@PTSBI-SBIN0001679-513943830447-NA                                                                   ,19/05/25 ,      100000.00     ,           0.00     ,0000513943830447       ,      222081.40  ",
    " 03/08/25  ,UPI-CRED-CRED.CLUB@AXISB-UTIB0000114-558106813592-PAYMENT ON CRED                                                        ,03/08/25 ,       89453.00     ,           0.00     ,0000558106813592       ,      187918.05  ",
]

_FULL_TXT = "\n" + _HEADER + "\n" + "\n".join(_ROWS) + "\n"


def _write_txt(tmp_path: Path, content: str) -> Path:
    f = tmp_path / "statement.txt"
    f.write_text(content)
    return f


def _parse(content: str, tmp_path: Path):
    return HdfcSavingsTXTParser().parse(_write_txt(tmp_path, content))


# ── Unit tests: helpers ───────────────────────────────────────────────────────

class TestParseDate:
    def test_dd_mm_yy(self):         assert _parse_date("20/04/25") == date(2025, 4, 20)
    def test_dd_mm_yyyy(self):       assert _parse_date("20/04/2025") == date(2025, 4, 20)
    def test_with_spaces(self):      assert _parse_date(" 20/04/25  ") == date(2025, 4, 20)
    def test_two_digit_year_26(self): assert _parse_date("01/04/26") == date(2026, 4, 1)
    def test_none_on_blank(self):    assert _parse_date("") is None
    def test_none_on_none(self):     assert _parse_date(None) is None


class TestParseAmount:
    def test_zero(self):             assert _parse_amount("           0.00     ") == Decimal("0.00")
    def test_credit(self):           assert _parse_amount("           1.00     ") == Decimal("1.00")
    def test_large(self):            assert _parse_amount("      100000.00     ") == Decimal("100000.00")
    def test_none_on_blank(self):    assert _parse_amount("") is None
    def test_none_on_none(self):     assert _parse_amount(None) is None


class TestParseRow:
    def _row(self, dr="           0.00     ", cr="           0.00     ",
             narration="TEST TXN", date_="20/04/25", bal="      278629.40  ", ref="0000123"):
        return {"Date": f" {date_}  ", "Narration": f" {narration}  ", "Value Dat": date_,
                "Debit Amount": dr, "Credit Amount": cr,
                "Chq/Ref Number": f" {ref}  ", "Closing Balance": bal}

    def test_credit_positive(self):
        txn = _parse_row(self._row(cr="           1.00     "))
        assert txn is not None
        assert txn.amount == Decimal("1.00")

    def test_debit_negative(self):
        txn = _parse_row(self._row(dr="      100000.00     "))
        assert txn is not None
        assert txn.amount == Decimal("-100000.00")

    def test_both_zero_skipped(self):
        assert _parse_row(self._row()) is None

    def test_balance_parsed(self):
        txn = _parse_row(self._row(cr="      278629.40  "))
        assert txn.balance == Decimal("278629.40")

    def test_reference_preserved(self):
        txn = _parse_row(self._row(cr="1.00", ref="0000511015965428"))
        assert txn.reference == "0000511015965428"

    def test_description_stripped(self):
        # Narration has lots of trailing spaces in the real format
        txn = _parse_row(self._row(cr="1.00",
                                   narration="NEFT CR-UTIB0000131-ROHAN VERMA      "))
        assert txn.description_raw == "NEFT CR-UTIB0000131-ROHAN VERMA"

    def test_none_on_missing_date(self):
        assert _parse_row(self._row(date_="", cr="1.00")) is None

    def test_none_on_empty_narration(self):
        assert _parse_row(self._row(narration="", cr="1.00")) is None


# ── Parser: detect ────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_hdfc_txt(self, tmp_path):
        assert HdfcSavingsTXTParser.detect(_write_txt(tmp_path, _FULL_TXT)) is True

    def test_true_for_csv_suffix(self, tmp_path):
        # HDFC's "Delimited" download can arrive as .csv — accepted by content.
        f = tmp_path / "statement.csv"
        f.write_text(_FULL_TXT)
        assert HdfcSavingsTXTParser.detect(f) is True

    def test_false_for_pdf_suffix(self, tmp_path):
        f = tmp_path / "statement.pdf"
        f.write_text(_FULL_TXT)
        assert HdfcSavingsTXTParser.detect(f) is False

    def test_false_for_axis_csv(self, tmp_path):
        axis_content = "IFSC Code :- UTIB0000131\nTran Date,CHQNO,PARTICULARS,DR,CR,BAL,SOL\n"
        assert HdfcSavingsTXTParser.detect(_write_txt(tmp_path, axis_content)) is False

    def test_false_on_exception(self, tmp_path):
        assert HdfcSavingsTXTParser.detect(tmp_path / "nonexistent.txt") is False


# ── Parser: parse ─────────────────────────────────────────────────────────────

class TestParse:
    def test_count(self, tmp_path):
        assert len(_parse(_FULL_TXT, tmp_path)) == 4

    def test_credit_positive(self, tmp_path):
        txns = _parse(_FULL_TXT, tmp_path)
        imps = next(t for t in txns if "IMPS-511015965428" in t.description_raw)
        assert imps.amount == Decimal("1.00")

    def test_debit_negative(self, tmp_path):
        txns = _parse(_FULL_TXT, tmp_path)
        upi = next(t for t in txns if "PRIYA" in t.description_raw)
        assert upi.amount == Decimal("-100000.00")

    def test_date_two_digit_year(self, tmp_path):
        txns = _parse(_FULL_TXT, tmp_path)
        assert txns[0].txn_date == date(2025, 4, 20)

    def test_balance_parsed(self, tmp_path):
        txns = _parse(_FULL_TXT, tmp_path)
        assert txns[0].balance == Decimal("278629.40")

    def test_description_verbatim_stripped(self, tmp_path):
        txns = _parse(_FULL_TXT, tmp_path)
        interest = next(t for t in txns if "QUARTERLY INTEREST" in t.description_raw)
        assert interest.description_raw == "QUARTERLY INTEREST CREDIT 50300742122261"

    def test_description_keeps_numeric_comma(self, tmp_path):
        row = (
            " 20/04/25,EMI 1,000 cashback,20/04/25,0.00,2,499.00,0000123,3,000.00"
        )
        txns = _parse("\n" + _HEADER + "\n" + row + "\n", tmp_path)
        assert len(txns) == 1
        assert txns[0].description_raw == "EMI 1,000 cashback"
        assert txns[0].amount == Decimal("2499.00")

    def test_no_header_returns_empty(self, tmp_path):
        assert _parse("Date,Foo,Bar\n01/04/25,test,test\n", tmp_path) == []

    def test_blank_leading_line_handled(self, tmp_path):
        # Real files start with a blank line before the header
        assert len(_parse(_FULL_TXT, tmp_path)) == 4

    def test_real_hdfc_format_penny_drop(self, tmp_path):
        """Verify a 1.00 penny-drop credit (common NACH verification row) is kept."""
        content = "\n" + _HEADER + "\n" + _ROWS[0] + "\n"
        txns = _parse(content, tmp_path)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("1.00")


# ── Cross-format detection (text vs delimited are different HDFC downloads) ──

_TEXT_STATEMENT = """
HDFC BANK Ltd.  Page No .: 1  Statement of accounts
MR. TEST USER            Account No : 50100162116816
--------  ----------------------------------------  ----------------  --------  ------------------  ------------------  ------------------
Date      Narration                                 Chq./Ref.No.      Value Dt  Withdrawal Amt.     Deposit Amt.      Closing Balance
--------  ----------------------------------------  ----------------  --------  ------------------  ------------------  ------------------
01/12/26  UPI-TEST-1234                             0000123           01/12/26           108.00                             99,892.00
"""


class TestCrossFormatDetect:
    def test_delimited_detect_false_for_text_statement(self, tmp_path):
        from parsers.hdfc_savings_txt import HdfcSavingsTXTParser
        assert HdfcSavingsTXTParser.detect(_write_txt(tmp_path, _TEXT_STATEMENT)) is False

    def test_delimited_detect_true_for_csv_suffix(self, tmp_path):
        from parsers.hdfc_savings_txt import HdfcSavingsTXTParser
        f = tmp_path / "statement.csv"
        f.write_text(_FULL_TXT)
        assert HdfcSavingsTXTParser.detect(f) is True

    def test_text_detect_false_for_delimited_statement(self, tmp_path):
        from parsers.hdfc_savings_text import HdfcSavingsTextParser
        assert HdfcSavingsTextParser.detect(_write_txt(tmp_path, _FULL_TXT)) is False


# ── Golden-file test ──────────────────────────────────────────────────────────

_FIXTURE_TXT  = Path(__file__).parent / "fixtures" / "hdfc_savings_sample.txt"
_FIXTURE_JSON = Path(__file__).parent / "fixtures" / "hdfc_savings_sample_expected.json"


@pytest.mark.skipif(
    not _FIXTURE_TXT.exists(),
    reason="No fixture TXT — drop real statement at tests/parsers/fixtures/hdfc_savings_sample.txt "
           "then run: python scripts/generate_fixture.py tests/parsers/fixtures/hdfc_savings_sample.txt",
)
def test_golden_file():
    txns = HdfcSavingsTXTParser().parse(_FIXTURE_TXT)
    assert len(txns) > 0, "Parser returned no transactions from fixture"

    if _FIXTURE_JSON.exists():
        expected = json.loads(_FIXTURE_JSON.read_text())["transactions"]
        assert len(txns) == len(expected)
        for actual, exp in zip(
            sorted(txns, key=lambda t: (t.txn_date, str(t.amount))),
            sorted(expected, key=lambda t: (t["txn_date"], t["amount"])),
        ):
            assert str(actual.txn_date) == exp["txn_date"]
            assert actual.amount == Decimal(exp["amount"])
            assert actual.description_raw == exp["description_raw"]
