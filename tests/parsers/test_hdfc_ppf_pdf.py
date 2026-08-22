"""
Tests for the HDFC PPF statement PDF parser.

Unit tests operate on raw row lists (as returned by pdfplumber) so no real
PDF is required. A golden-file test wires up the full parser against the
real statement in data/ppf/ if that file is present.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.hdfc_ppf_pdf import _parse_amount, _parse_date, _parse_row, detect, parse


def _row(
    date_="06/06/2026",
    narration="NBSubscriptionHDFCXXXX1234B9C8-Cr-\n50100029872087 -ROHANVERMA",
    chq="",
    value_date="06/06/2026",
    withdrawal="",
    deposit="1,000.00",
    balance="292,645.00",
):
    return [date_, narration, chq, value_date, withdrawal, deposit, balance]


class TestParseDate:
    def test_dd_mm_yyyy(self):      assert _parse_date("06/06/2026") == date(2026, 6, 6)
    def test_with_spaces(self):     assert _parse_date("  06/06/2026  ") == date(2026, 6, 6)
    def test_none_on_empty(self):   assert _parse_date("") is None
    def test_none_on_none(self):    assert _parse_date(None) is None
    def test_none_on_garbage(self): assert _parse_date("STATEMENTSUMMARY :-") is None


class TestParseAmount:
    def test_plain(self):              assert _parse_amount("1000.00") == Decimal("1000.00")
    def test_with_commas(self):        assert _parse_amount("2,92,645.00") == Decimal("292645.00")
    def test_empty_returns_none(self): assert _parse_amount("") is None
    def test_none_returns_none(self):  assert _parse_amount(None) is None


class TestParseRow:
    def test_deposit_row(self):
        row = _parse_row(_row())
        assert row is not None
        assert row.txn_date == date(2026, 6, 6)
        assert row.deposit == Decimal("1000.00")
        assert row.withdrawal is None
        assert row.closing_balance == Decimal("292645.00")

    def test_withdrawal_row(self):
        row = _parse_row(_row(deposit="", withdrawal="500.00", balance="100.00"))
        assert row is not None
        assert row.withdrawal == Decimal("500.00")
        assert row.deposit is None

    def test_narration_kept_verbatim(self):
        narration = "NBSubscriptionHDFCXXXX1234B9C8-Cr-\n50100029872087 -ROHANVERMA"
        row = _parse_row(_row(narration=narration))
        assert row.narration == narration

    def test_missing_date_skipped(self):
        assert _parse_row(_row(date_="")) is None

    def test_missing_balance_skipped(self):
        assert _parse_row(_row(balance="")) is None

    def test_wrong_column_count_skipped(self):
        assert _parse_row(["06/06/2026", "x", "", "06/06/2026", "", "292,645.00"]) is None

    def test_header_row_skipped(self):
        assert _parse_row(["Date", "Narration", "Chq./Ref.No.", "ValueDt", "WithdrawalAmt.", "DepositAmt.", "ClosingBalance"]) is None

    def test_summary_row_skipped(self):
        assert _parse_row(["291,645.00 0 1 0.00 1,000.00 292,645.00", None, None, None, None, None, None]) is None


class TestDetect:
    def test_false_for_non_pdf(self, tmp_path):
        f = tmp_path / "statement.txt"
        f.write_text("hdfc bank public provident fund")
        assert detect(f) is False

    def test_false_for_unreadable_pdf(self, tmp_path):
        f = tmp_path / "ppf.pdf"
        f.write_bytes(b"not a pdf")
        assert detect(f) is False


# ── Golden-file test ──────────────────────────────────────────────────────────

_FIXTURE = Path(__file__).parents[2] / "data" / "ppf" / "hdfc_ppf_doc.pdf"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No HDFC PPF fixture PDF in data/ppf/")
def test_golden_detect():
    assert detect(_FIXTURE) is True


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No HDFC PPF fixture PDF in data/ppf/")
def test_golden_account_number():
    account_no, _ = parse(_FIXTURE)
    assert account_no == "55000009991234"


@pytest.mark.skipif(not _FIXTURE.exists(), reason="No HDFC PPF fixture PDF in data/ppf/")
def test_golden_row():
    _, rows = parse(_FIXTURE)
    assert len(rows) == 1
    row = rows[0]
    assert row.txn_date == date(2026, 6, 6)
    assert row.deposit == Decimal("1000.00")
    assert row.withdrawal is None
    assert row.closing_balance == Decimal("292645.00")
