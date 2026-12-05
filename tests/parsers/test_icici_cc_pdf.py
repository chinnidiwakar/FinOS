"""
Tests for parsers/icici_cc_pdf.py.

Unit tests cover helper functions and the detect() guard.
Golden-file tests run against data/email-statements/amazon_icici.pdf when
it is present (password: arun1806).
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from parsers.icici_cc_pdf import (
    IciciCCPDFParser,
    _extract_txns_from_text,
    _parse_date,
    _parse_amount,
)

_FIXTURE = Path(__file__).parents[2] / "data" / "email-statements" / "amazon_icici.pdf"
_PASSWORD = "arun1806"
_SKIP = pytest.mark.skipif(not _FIXTURE.exists(), reason="Fixture PDF not present")


class TestParseDate:
    def test_standard(self):  assert _parse_date("04/06/2026") == date(2026, 6, 4)
    def test_with_spaces(self): assert _parse_date("  04/06/2026  ") == date(2026, 6, 4)
    def test_invalid(self):  assert _parse_date("not-a-date") is None


class TestParseAmount:
    def test_plain(self):           assert _parse_amount("1000.00") == Decimal("1000")
    def test_commas(self):          assert _parse_amount("18,424.00") == Decimal("18424")
    def test_backtick_prefix(self): assert _parse_amount("`18424.00") == Decimal("18424")
    def test_rupee_prefix(self):    assert _parse_amount("₹1000.00") == Decimal("1000")
    def test_invalid(self):         assert _parse_amount("N/A") is None


class TestExtractTxns:
    def test_credit_row_positive(self):
        text = "04/06/2026 1 AMAZON PAY REFUND 100 930.00 CR"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount > 0
        assert txns[0].extra["txn_type"].value == "refund"

    def test_payment_credit_is_card_payment(self):
        text = "04/06/2026 1 PAYMENT RECEIVED THANK YOU 100 930.00 CR"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].extra["txn_type"].value == "cc_payment"

    def test_debit_row_negative(self):
        text = "04/06/2026 1 SWIGGY ORDER 100 250.00"
        txns = _extract_txns_from_text(text)
        assert len(txns) == 1
        assert txns[0].amount < 0

    def test_zero_amount_skipped(self):
        text = "04/06/2026 1 SOME TXN 100 0.00"
        assert _extract_txns_from_text(text) == []


class TestDetect:
    def test_false_for_txt(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("icici bank credit card")
        assert IciciCCPDFParser.detect(f) is False

    def test_false_for_bad_pdf(self, tmp_path):
        f = tmp_path / "test.pdf"
        f.write_bytes(b"not a real pdf")
        assert IciciCCPDFParser.detect(f) is False


@_SKIP
def test_golden_detect():
    assert IciciCCPDFParser.detect(_FIXTURE, password=_PASSWORD) is True


@_SKIP
def test_golden_txn_count():
    parser = IciciCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    assert len(txns) >= 5, f"Expected ≥5 transactions, got {len(txns)}"


@_SKIP
def test_golden_no_zero_amounts():
    parser = IciciCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    for t in txns:
        assert t.amount != Decimal(0), f"Zero-amount leaked: {t.description_raw!r}"


@_SKIP
def test_golden_debits_negative_credits_positive():
    from api.models.transactions import TxnType
    parser = IciciCCPDFParser(password=_PASSWORD)
    txns = parser.parse(_FIXTURE)
    for t in txns:
        txn_type = t.extra.get("txn_type")
        if txn_type == TxnType.cc_payment:
            assert t.amount > 0, f"cc_payment should be positive: {t}"
        else:
            assert t.amount < 0, f"standard debit should be negative: {t}"


@_SKIP
def test_golden_statement_summary():
    parser = IciciCCPDFParser(password=_PASSWORD)
    summary = parser.statement_summary(_FIXTURE)
    assert summary is not None
    assert summary.total_due > 0
    assert summary.due_date is not None
    assert summary.last4 == "5008"
