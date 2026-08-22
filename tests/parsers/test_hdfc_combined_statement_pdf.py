"""
Tests for the HDFC "Combined Email Statement" PDF parser.

Unit tests validate the pure line-processing core (_extract_transactions,
_parse_date, _parse_amount) using plain Python lists — no file I/O required,
and no real statement fixture is checked in (would leak a real person's bank
data). Lines below mirror the real layout's shape with fabricated values.
"""

from datetime import date
from decimal import Decimal

from parsers.hdfc_combined_statement_pdf import (
    _extract_transactions,
    _parse_amount,
    _parse_date,
)


class TestParseDate:
    def test_standard(self):        assert _parse_date("03/11/2025") == date(2025, 11, 3)
    def test_with_spaces(self):     assert _parse_date("  03/11/2025  ") == date(2025, 11, 3)
    def test_wrong_format(self):    assert _parse_date("03-11-2025") is None
    def test_garbage(self):         assert _parse_date("not-a-date") is None


class TestParseAmount:
    def test_with_commas(self):     assert _parse_amount("1,80,822.28") == Decimal("180822.28")
    def test_plain(self):           assert _parse_amount("0.00") == Decimal("0.00")
    def test_none_on_empty(self):   assert _parse_amount("") is None
    def test_none_on_none(self):    assert _parse_amount(None) is None
    def test_none_on_garbage(self): assert _parse_amount("abc") is None


_LINES = [
    "Page 2 of 4",
    "Arun Test",
    "Customer ID : 99999999 Account Branch : 100",
    "Account Number : 11112222333344 Some Branch",
    "Savings Account Details",
    "Opening Balance : 1,000.00 Limit : 0.00",
    "Txn Date Narration Withdrawals Deposits Closing Balance",
    "01/01/2025 UPI-TEST MERCHANT-test@upi 0.00 500.00 1,500.00",
    "more narration text wrapped",
    "Value Dt 01/01/2025 Ref 123456789012",
    "02/01/2025 SELF TRANSFER OUT 200.00 0.00 1,300.00",
    "SUMMARY",
    "Opening Balance Debit Amount Credit Amount Closing Balance",
    "1,000.00 200.00 500.00 1,300.00",
    "Debit Count Credit Count",
    "1 1",
]


class TestExtractTransactions:
    def test_finds_both_transactions(self):
        txns = _extract_transactions(_LINES)
        assert len(txns) == 2

    def test_credit_row(self):
        txns = _extract_transactions(_LINES)
        t = txns[0]
        assert t.txn_date == date(2025, 1, 1)
        assert t.amount == Decimal("500.00")
        assert t.balance == Decimal("1500.00")
        assert "UPI-TEST MERCHANT-test@upi" in t.description_raw
        # wrapped continuation lines are joined into the same narration
        assert "more narration text wrapped" in t.description_raw
        assert "Ref 123456789012" in t.description_raw

    def test_debit_row_is_negative(self):
        txns = _extract_transactions(_LINES)
        t = txns[1]
        assert t.txn_date == date(2025, 1, 2)
        assert t.amount == Decimal("-200.00")
        assert t.balance == Decimal("1300.00")
        assert t.description_raw == "SELF TRANSFER OUT"

    def test_ignores_lines_before_section_start(self):
        lines_without_section = [line for line in _LINES if line != "Savings Account Details"]
        # Without the section marker, nothing should ever be collected.
        assert _extract_transactions(lines_without_section) == []

    def test_stops_at_summary(self):
        # The SUMMARY totals row ("1,000.00 200.00 500.00 1,300.00") must not
        # be mistaken for a third transaction.
        txns = _extract_transactions(_LINES)
        assert all(t.description_raw not in ("", "Debit Count Credit Count") for t in txns)
        assert len(txns) == 2

    def test_zero_zero_row_is_skipped(self):
        lines = [
            "Savings Account Details",
            "Txn Date Narration Withdrawals Deposits Closing Balance",
            "01/01/2025 NO-OP ROW 0.00 0.00 1,000.00",
            "SUMMARY",
        ]
        assert _extract_transactions(lines) == []

    def test_no_savings_section_returns_empty(self):
        assert _extract_transactions(["just some random text", "no markers here"]) == []
