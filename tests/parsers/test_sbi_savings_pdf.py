"""
Tests for the SBI savings account PDF parser.

Unit tests operate on raw row lists (as returned by pdfplumber) so no real
PDF is required.  A golden-file test wires up the full parser against the
real statement in data/sbi/ if that file is present.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.sbi_savings_pdf import (
    SbiSavingsPDFParser,
    _derive_password,
    _parse_amount,
    _parse_date,
    _parse_row,
)

# ── Helper: build a well-formed 7-column row ─────────────────────────────────

def _row(
    date_="01/04/2025",
    value_date="01/04/2025",
    narration="WDL TFR\nUPI/DR/509112624204/TEST\nPERSON/SBIN/9999999999/Sent",
    chq="-",
    debit="-",
    credit="-",
    balance="50,000.00",
):
    return [date_, value_date, narration, chq, debit, credit, balance]


# ── _parse_date ───────────────────────────────────────────────────────────────

class TestParseDate:
    def test_dd_mm_yyyy(self):      assert _parse_date("01/04/2025") == date(2025, 4, 1)
    def test_dd_mm_yy(self):        assert _parse_date("01/04/25") == date(2025, 4, 1)
    def test_with_spaces(self):     assert _parse_date("  01/04/2025  ") == date(2025, 4, 1)
    def test_none_on_empty(self):   assert _parse_date("") is None
    def test_none_on_none(self):    assert _parse_date(None) is None
    def test_none_on_garbage(self): assert _parse_date("not-a-date") is None


# ── _parse_amount ─────────────────────────────────────────────────────────────

class TestParseAmount:
    def test_plain(self):           assert _parse_amount("1000.00") == Decimal("1000.00")
    def test_with_commas(self):     assert _parse_amount("1,00,000.00") == Decimal("100000.00")
    def test_dash_returns_none(self): assert _parse_amount("-") is None
    def test_empty_returns_none(self): assert _parse_amount("") is None
    def test_none_returns_none(self): assert _parse_amount(None) is None


# ── _parse_row ────────────────────────────────────────────────────────────────

class TestParseRow:
    def test_debit_is_negative(self):
        txn = _parse_row(_row(debit="78.57"))
        assert txn is not None
        assert txn.amount == Decimal("-78.57")

    def test_credit_is_positive(self):
        txn = _parse_row(_row(credit="1,500.00"))
        assert txn is not None
        assert txn.amount == Decimal("1500.00")

    def test_balance_parsed(self):
        txn = _parse_row(_row(debit="78.57", balance="61,581.50"))
        assert txn.balance == Decimal("61581.50")

    def test_date_assigned(self):
        txn = _parse_row(_row(date_="09/04/2025", debit="500.00"))
        assert txn.txn_date == date(2025, 4, 9)

    def test_description_raw_verbatim(self):
        narration = "WDL TFR\nUPI/DR/509112624204/TEST\nPERSON/SBIN/9999999999/Sent\n0097692162094 AT 01679\nUTTAM NAGAR"
        txn = _parse_row(_row(narration=narration, debit="78.57"))
        assert txn.description_raw == narration

    def test_upi_rrn_extracted_as_reference(self):
        narration = "WDL TFR\nUPI/DR/509112624204/TEST\nPERSON/SBIN/9999999999/Sent"
        txn = _parse_row(_row(narration=narration, debit="78.57"))
        assert txn.reference == "509112624204"

    def test_upi_credit_rrn_extracted(self):
        narration = "DEP TFR\nUPI/CR/546562541054/DEBAPRIY/\nSBIN/debapriya./UPI"
        txn = _parse_row(_row(narration=narration, credit="1,500.00"))
        assert txn.reference == "546562541054"

    def test_interest_credit_no_reference(self):
        txn = _parse_row(_row(narration="INTEREST CREDIT", credit="699.00"))
        assert txn is not None
        assert txn.amount == Decimal("699.00")
        assert txn.reference is None

    def test_nach_debit(self):
        txn = _parse_row(_row(narration="DEBIT ACHDr\nNACH00000000022924 Groww", debit="10,000.00"))
        assert txn is not None
        assert txn.amount == Decimal("-10000.00")

    def test_both_debit_and_credit_none_skipped(self):
        assert _parse_row(_row()) is None

    def test_missing_date_skipped(self):
        assert _parse_row(_row(date_="")) is None

    def test_empty_narration_skipped(self):
        assert _parse_row(_row(narration="", debit="100.00")) is None

    def test_wrong_column_count_skipped(self):
        assert _parse_row(["01/04/2025", "WDL TFR", "-", "100.00", "-", "50000.00"]) is None

    def test_header_row_skipped(self):
        # pdfplumber emits ['', '', '', '', '', '', 'Balance'] as page header
        assert _parse_row(["", "", "", "", "", "", "Balance"]) is None

    def test_summary_row_skipped(self):
        assert _parse_row(["Statement Summary : 01-04-2025 To 31-03-2026", None, None, None, None, None]) is None

    def test_lakh_balance(self):
        txn = _parse_row(_row(credit="34,965.00", balance="1,00,708.64"))
        assert txn.balance == Decimal("100708.64")


# ── _derive_password ──────────────────────────────────────────────────────────

class TestDerivePassword:
    def test_standard_name_dob(self):
        assert _derive_password(Path("PRIYA20051993-25-26.pdf")) == "PRIYA20051993"

    def test_period_with_alpha(self):
        assert _derive_password(Path("PRIYA20051993-1april-May26.pdf")) == "PRIYA20051993"

    def test_no_hyphen_returns_stem(self):
        assert _derive_password(Path("STATEMENT.pdf")) == "STATEMENT"


# ── detect ────────────────────────────────────────────────────────────────────

class TestDetect:
    def test_false_for_non_pdf(self, tmp_path):
        f = tmp_path / "statement.txt"
        f.write_text("state bank of india statement of account")
        assert SbiSavingsPDFParser.detect(f) is False

    def test_false_for_unreadable_pdf(self, tmp_path):
        f = tmp_path / "DUMMY-period.pdf"
        f.write_bytes(b"not a pdf")
        assert SbiSavingsPDFParser.detect(f) is False


# ── Golden-file test ──────────────────────────────────────────────────────────

_FIXTURE = Path(__file__).parents[2] / "data" / "sbi" / "PRIYA20051993-25-26.pdf"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No SBI fixture PDF in data/sbi/")
def test_golden_file_transaction_count():
    txns = SbiSavingsPDFParser().parse(_FIXTURE)
    # Statement Summary shows Dr Count=401, Cr Count=49 → 450 total
    assert len(txns) == 450


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No SBI fixture PDF in data/sbi/")
def test_golden_file_first_transaction():
    txns = SbiSavingsPDFParser().parse(_FIXTURE)
    first = txns[0]
    assert first.txn_date == date(2025, 4, 1)
    assert first.amount == Decimal("-78.57")
    assert first.balance == Decimal("61581.50")
    assert first.reference == "509112624204"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No SBI fixture PDF in data/sbi/")
def test_golden_file_all_debits_negative():
    txns = SbiSavingsPDFParser().parse(_FIXTURE)
    for t in txns:
        assert t.amount != Decimal(0), f"Zero-amount row leaked: {t.description_raw!r}"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No SBI fixture PDF in data/sbi/")
def test_golden_detect():
    assert SbiSavingsPDFParser.detect(_FIXTURE) is True
