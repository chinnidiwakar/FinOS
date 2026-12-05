"""
Tests for parsers/axis_cc_pdf.py.

Unit tests cover helper functions and the detect() guard.
Golden-file tests run against data/email-statements/axis_neo.pdf and
axis_select.pdf when present (password: ARUN1806).
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.axis_cc_pdf import (
    AxisCCPDFParser,
    _extract_txns_from_text,
    _parse_date,
    _parse_amount,
)

_FIXTURE_NEO    = Path(__file__).parents[2] / "data" / "email-statements" / "axis_neo.pdf"
_FIXTURE_SELECT = Path(__file__).parents[2] / "data" / "email-statements" / "axis_select.pdf"
_PASSWORD = "ARUN1806"

_SKIP_NEO    = pytest.mark.skipif(not _FIXTURE_NEO.exists(),    reason="axis_neo.pdf not present")
_SKIP_SELECT = pytest.mark.skipif(not _FIXTURE_SELECT.exists(), reason="axis_select.pdf not present")


class TestParseDate:
    def test_standard(self):  assert _parse_date("02/07/2026") == date(2026, 7, 2)
    def test_invalid(self):   assert _parse_date("bad") is None


class TestParseAmount:
    def test_plain(self):       assert _parse_amount("2554.20") == Decimal("2554.20")
    def test_commas(self):      assert _parse_amount("2,68,900.00") == Decimal("268900.00")
    def test_invalid(self):     assert _parse_amount("N/A") is None


class TestExtractTxns:
    _header = "DATE TRANSACTION DETAILS MERCHANT CATEGORY AMOUNT (Rs.)"

    def test_debit_row(self):
        text = self._header + "\n01/06/2026 SWIGGY FOOD 250.00 Dr"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount < 0

    def test_credit_row(self):
        text = self._header + "\n01/06/2026 PAYMENT THANK YOU 2554.20 Cr\n**** End of Statement ****"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount > 0
        assert txns[0].extra["txn_type"].value == "cc_payment"

    def test_refund_credit_is_not_a_card_payment(self):
        text = self._header + "\n01/06/2026 AMAZON REFUND 2554.20 Cr"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount > 0
        assert txns[0].extra["txn_type"].value == "refund"

    def test_end_marker_stops_parse(self):
        text = (
            self._header
            + "\n01/06/2026 SWIGGY FOOD 100.00 Dr"
            + "\n**** End of Statement ****"
            + "\n02/06/2026 AFTER END 50.00 Dr"
        )
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1

    def test_zero_amount_skipped(self):
        text = self._header + "\n01/06/2026 SOMETHING 0.00 Dr"
        assert _extract_txns_from_text(text) == []


class TestDetect:
    def test_false_for_txt(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("axis credit card statement")
        assert AxisCCPDFParser.detect(f) is False

    def test_false_for_bad_pdf(self, tmp_path):
        f = tmp_path / "test.pdf"
        f.write_bytes(b"not a real pdf")
        assert AxisCCPDFParser.detect(f) is False


@_SKIP_NEO
def test_golden_neo_detect():
    assert AxisCCPDFParser.detect(_FIXTURE_NEO, password=_PASSWORD) is True


@_SKIP_NEO
def test_golden_neo_txns():
    parser = AxisCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE_NEO)
    assert len(txns) >= 1
    for t in txns:
        assert t.amount != Decimal(0)


@_SKIP_NEO
def test_golden_neo_summary():
    parser = AxisCCPDFParser(password=_PASSWORD)
    summary = parser.statement_summary(_FIXTURE_NEO)
    assert summary is not None
    assert summary.total_due > 0
    assert summary.due_date is not None
    assert summary.last4 == "5184"


@_SKIP_SELECT
def test_golden_select_summary():
    parser = AxisCCPDFParser(password=_PASSWORD)
    summary = parser.statement_summary(_FIXTURE_SELECT)
    assert summary is not None
    assert summary.total_due > 0
    assert summary.last4 == "1689"


@_SKIP_NEO
def test_golden_neo_cc_payment_positive():
    from api.models.transactions import TxnType
    parser = AxisCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE_NEO)
    for t in txns:
        if t.extra.get("txn_type") == TxnType.cc_payment:
            assert t.amount > 0
        else:
            assert t.amount < 0
