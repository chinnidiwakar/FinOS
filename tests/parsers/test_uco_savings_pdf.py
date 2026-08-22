"""
Tests for the UCO Bank savings account PDF parser.

Unit tests validate helpers (_parse_date, _parse_decimal, _split_date_line)
using plain strings — no file I/O required.  A golden-file test runs the
full parser against the real statement in data/uco/ if that file is present.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.uco_savings_pdf import (
    UcoBankSavingsPDFParser,
    _parse_date,
    _parse_decimal,
    _split_date_line,
)

# ── _parse_date ───────────────────────────────────────────────────────────────

class TestParseDate:
    def test_standard(self):         assert _parse_date("01-Apr-2025") == date(2025, 4, 1)
    def test_with_spaces(self):      assert _parse_date("  14-Apr-2025  ") == date(2025, 4, 14)
    def test_none_on_empty(self):    assert _parse_date("") is None
    def test_none_on_garbage(self):  assert _parse_date("not-a-date") is None
    def test_wrong_format(self):     assert _parse_date("01/04/2025") is None


# ── _parse_decimal ────────────────────────────────────────────────────────────

class TestParseDecimal:
    def test_integer(self):          assert _parse_decimal("150000") == Decimal("150000")
    def test_with_decimals(self):    assert _parse_decimal("257509.77") == Decimal("257509.77")
    def test_with_commas(self):      assert _parse_decimal("1,00,000.00") == Decimal("100000.00")
    def test_none_on_empty(self):    assert _parse_decimal("") is None
    def test_none_on_garbage(self):  assert _parse_decimal("abc") is None


# ── _split_date_line ──────────────────────────────────────────────────────────

class TestSplitDateLine:
    def test_no_inline_desc(self):
        result = _split_date_line("01-Apr-2025 104851 257509.77")
        assert result is not None
        date_str, inline_desc, amount_str, balance_str = result
        assert date_str == "01-Apr-2025"
        assert inline_desc == ""
        assert amount_str == "104851"
        assert balance_str == "257509.77"

    def test_inline_desc(self):
        result = _split_date_line("18-Apr-2025 mNEFTHDFC0000093RAJNI GANJU 23000 4509.77")
        assert result is not None
        date_str, inline_desc, amount_str, balance_str = result
        assert date_str == "18-Apr-2025"
        assert inline_desc == "mNEFTHDFC0000093RAJNI GANJU"
        assert amount_str == "23000"
        assert balance_str == "4509.77"

    def test_decimal_amount(self):
        # LPG subsidy credited as small decimal amount
        result = _split_date_line("09-Jun-2025 APBS: IOCL LPG SUBSIDY 37.76 133343.53")
        assert result is not None
        _, inline_desc, amount_str, balance_str = result
        assert inline_desc == "APBS: IOCL LPG SUBSIDY"
        assert amount_str == "37.76"
        assert balance_str == "133343.53"

    def test_desc_with_embedded_digits(self):
        # Reference code contains digits but is not a standalone numeric token
        result = _split_date_line("26-May-2026 AMC ATMCRDApr26toMar271194 354 134669.05")
        assert result is not None
        _, inline_desc, amount_str, balance_str = result
        assert "AMC" in inline_desc
        assert amount_str == "354"
        assert balance_str == "134669.05"

    def test_unit_amount(self):
        # Tiny 1-rupee debit
        result = _split_date_line("21-Jul-2025 1 819028.53")
        assert result is not None
        _, _, amount_str, balance_str = result
        assert amount_str == "1"
        assert balance_str == "819028.53"

    def test_not_a_date_line(self):
        assert _split_date_line("PFMSTRTR25091421756301042025 1") is None

    def test_only_one_number_returns_none(self):
        assert _split_date_line("01-Apr-2025 257509.77") is None

    def test_no_numbers_returns_none(self):
        assert _split_date_line("01-Apr-2025 NEFT CREDIT") is None


# ── detect ────────────────────────────────────────────────────────────────────

class TestDetect:
    def test_false_for_non_pdf(self, tmp_path):
        f = tmp_path / "statement.txt"
        f.write_text("uco bank ucba0 statement")
        assert UcoBankSavingsPDFParser.detect(f) is False

    def test_false_for_unreadable_pdf(self, tmp_path):
        f = tmp_path / "statement.pdf"
        f.write_bytes(b"not a pdf")
        assert UcoBankSavingsPDFParser.detect(f) is False


# ── Golden-file tests ─────────────────────────────────────────────────────────

_FIXTURE = Path(__file__).parents[2] / "data" / "uco" / "UCO Account Statement.pdf"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_detect():
    assert UcoBankSavingsPDFParser.detect(_FIXTURE) is True


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_transaction_count():
    txns = UcoBankSavingsPDFParser().parse(_FIXTURE)
    # 82 transactions from 01-Apr-2025 to 29-May-2026
    assert len(txns) == 82


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_first_transaction():
    txns = UcoBankSavingsPDFParser().parse(_FIXTURE)
    first = txns[0]
    assert first.txn_date == date(2025, 4, 1)
    assert first.amount == Decimal("104851.00")   # PFM credit
    assert first.balance == Decimal("257509.77")


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_closing_balance():
    txns = UcoBankSavingsPDFParser().parse(_FIXTURE)
    assert txns[-1].balance == Decimal("254899.05")


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_no_zero_amounts():
    txns = UcoBankSavingsPDFParser().parse(_FIXTURE)
    for t in txns:
        assert t.amount != Decimal(0), f"Zero-amount row leaked: {t.description_raw!r}"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No UCO fixture PDF in data/uco/")
def test_golden_signs():
    txns = UcoBankSavingsPDFParser().parse(_FIXTURE)
    # Second transaction should be a debit (MPAY withdrawal of 150000)
    second = txns[1]
    assert second.amount == Decimal("-150000.00")
    assert second.txn_date == date(2025, 4, 4)
