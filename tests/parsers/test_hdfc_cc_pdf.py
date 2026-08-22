"""
Tests for parsers/hdfc_cc_pdf.py.

Unit tests cover helper functions and the detect() guard.
Golden-file tests run against data/email-statements/hdfc_infinity.pdf when
present (password: ARUN1806).
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.hdfc_cc_pdf import (
    HdfcCCPDFParser,
    _extract_txns_from_text,
    _parse_date,
    _parse_summary_date,
    _parse_amount,
)

_FIXTURE = Path(__file__).parents[2] / "data" / "email-statements" / "hdfc_infinity.pdf"
_PASSWORD = "ARUN1806"
_SKIP = pytest.mark.skipif(not _FIXTURE.exists(), reason="Fixture PDF not present")


class TestParseDate:
    def test_standard(self):  assert _parse_date("16/04/2026") == date(2026, 4, 16)
    def test_invalid(self):   assert _parse_date("bad") is None


class TestParseSummaryDate:
    def test_dd_mon_yyyy(self):   assert _parse_summary_date("04 Jun, 2026") == date(2026, 6, 4)
    def test_dd_month_yyyy(self): assert _parse_summary_date("04 June, 2026") == date(2026, 6, 4)
    def test_invalid(self):       assert _parse_summary_date("not-a-date") is None


class TestParseAmount:
    def test_plain(self):       assert _parse_amount("1000.00") == Decimal("1000")
    def test_commas(self):      assert _parse_amount("34,884.00") == Decimal("34884")
    def test_c_prefix(self):    assert _parse_amount("C1000.00") == Decimal("1000")
    def test_invalid(self):     assert _parse_amount("X") is None


class TestExtractTxns:
    def test_debit_row_negative(self):
        text = "16/04/2026| 18:02 SWIGGY FOOD ORDER C 250.00 l"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount < 0

    def test_credit_row_positive(self):
        # Credit: amount on same line with "+", description on next line
        text = "16/04/2026| 18:02 + C 1000.00 l\nPAYMENT RECEIVED"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount > 0

    def test_zero_amount_skipped(self):
        text = "16/04/2026| 18:02 SOMETHING C 0.00 l"
        assert _extract_txns_from_text(text) == []


class TestExtractTxnsYearEnd:
    """
    Regression guard: the annual "Year End Statement & Summary" uses a totally
    different single-line layout (dash-dated, DR/CR suffix, no time, no "C"
    glyph) from the regular monthly statement above. Previously unhandled —
    silently returned 0 transactions for a real statement with a full year of
    real history. See CLAUDE.md 2026-06-25 entry.
    """

    def test_debit_row_negative(self):
        from api.models.transactions import TxnType
        text = "04-Apr-2025 UPI-M/S.BANSAL CORPORATION PR 50.00 DR 411234XXXXXX3410"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("-50.00")
        assert txns[0].extra["txn_type"] == TxnType.standard

    def test_payment_received_row_is_cc_payment(self):
        from api.models.transactions import TxnType
        text = "16-Apr-2025 ONLINE TRF - PYMT RECD - THANK YOU 17,520.00 CR 411234XXXXXX3410"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("17520.00")
        assert txns[0].extra["txn_type"] == TxnType.cc_payment

    def test_non_payment_credit_is_refund(self):
        from api.models.transactions import TxnType
        text = "10-May-2025 AMAZON REFUND ORDER 499.00 CR 411234XXXXXX3410"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("499.00")
        assert txns[0].extra["txn_type"] == TxnType.refund

    def test_date_parsed(self):
        text = "22-Mar-2026 UPI-AJEET KUMAR GUPTA 40.00 DR 411234XXXXXX3410"
        txns = _extract_txns_from_text(text)
        assert txns[0].txn_date == date(2026, 3, 22)

    def test_does_not_collide_with_monthly_format(self):
        # Monthly-format line in the same text block must still parse via the
        # original regex, not get double-matched by the year-end pattern.
        text = "16/04/2026| 18:02 SWIGGY FOOD ORDER C 250.00 l"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount == Decimal("-250.00")


class TestDetect:
    def test_false_for_txt(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("hdfc bank credit card statement")
        assert HdfcCCPDFParser.detect(f) is False

    def test_false_for_bad_pdf(self, tmp_path):
        f = tmp_path / "test.pdf"
        f.write_bytes(b"not a real pdf")
        assert HdfcCCPDFParser.detect(f) is False


@_SKIP
def test_golden_detect():
    assert HdfcCCPDFParser.detect(_FIXTURE, password=_PASSWORD) is True


@_SKIP
def test_golden_txn_count():
    parser = HdfcCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    assert len(txns) >= 20, f"Expected ≥20 transactions, got {len(txns)}"


@_SKIP
def test_golden_no_zero_amounts():
    parser = HdfcCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    for t in txns:
        assert t.amount != Decimal(0)


@_SKIP
def test_golden_has_credit():
    from api.models.transactions import TxnType
    parser = HdfcCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    credits = [t for t in txns if t.extra.get("txn_type") == TxnType.cc_payment]
    assert len(credits) >= 1, "Expected at least one cc_payment (credit) row"


@_SKIP
def test_golden_signs_correct():
    from api.models.transactions import TxnType
    parser = HdfcCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    for t in txns:
        if t.extra.get("txn_type") == TxnType.cc_payment:
            assert t.amount > 0
        else:
            assert t.amount < 0


@_SKIP
def test_golden_summary():
    parser = HdfcCCPDFParser(password=_PASSWORD)
    summary = parser.statement_summary(_FIXTURE)
    assert summary is not None
    assert summary.total_due > 0
    assert summary.due_date is not None
    assert summary.last4 == "3410"
    assert "2026" in summary.statement_period
