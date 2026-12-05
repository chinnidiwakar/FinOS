"""
Tests for the Axis Bank "Interactive One Glance Statement" (relationship
statement) PDF parser.

Unit tests validate the pure line-processing core (_extract_transactions,
_parse_date, _parse_amount) using plain Python lists — no file I/O required,
and no real statement fixture is checked in (would leak a real person's bank
data). Lines below mirror the real layout's shape with fabricated values.
"""

from datetime import date
from decimal import Decimal

from parsers.axis_relationship_statement_pdf import (
    _extract_transactions,
    _parse_amount,
    _parse_date,
)


class TestParseDate:
    def test_standard(self):        assert _parse_date("01-05-2026") == date(2026, 5, 1)
    def test_wrong_format(self):    assert _parse_date("01/05/2026") is None
    def test_garbage(self):         assert _parse_date("not-a-date") is None


class TestParseAmount:
    def test_with_commas(self):     assert _parse_amount("11,98,527.22") == Decimal("1198527.22")
    def test_none_on_empty(self):   assert _parse_amount("") is None
    def test_none_on_garbage(self): assert _parse_amount("abc") is None


_LINES = [
    "Savings account(s)",
    "Summary",
    "Account no. Branch IFSC code MICR code Currency Balance Type",
    "XXXXXXXXXXX0129 SOME BRANCH UTIB0000131 110211019 INR 1,300.00 Cr",
    "Total 1,300.00",
    "Statement for account no. XXXXXXXXXXX0129 for the period from 01-05-2026 to 31-05-2026",
    "Scheme name: TEST SCHEME Joint Holder : -",
    "Date Transaction details Chq no. Withdrawal Deposits Balance",
    "Opening Balance 1,000.00",
    "01-05-2026 ACH-DR-TESTCO-0000ABCDEFGHIJKL12 500.00 0.00 500.00",
    "1201160186-UTIB7",
    "02-05-2026 UPI/P2M/612136451134/MERCHANT NAME 0.00 800.00 1,300.00",
    "Page 3 of 7",
    "Closing Balance 1,300.00",
    "Total 800.00 500.00",
    "Deposit(s)",
]


class TestExtractTransactions:
    def test_finds_both_transactions(self):
        txns = _extract_transactions(_LINES)
        assert len(txns) == 2

    def test_debit_row_with_wrapped_narration(self):
        txns = _extract_transactions(_LINES)
        t = txns[0]
        assert t.txn_date == date(2026, 5, 1)
        assert t.amount == Decimal("-500.00")
        assert t.balance == Decimal("500.00")
        assert "ACH-DR-TESTCO" in t.description_raw
        assert "1201160186-UTIB7" in t.description_raw  # wrapped continuation joined in
        assert t.reference is not None  # ACH ref extractable

    def test_credit_row(self):
        txns = _extract_transactions(_LINES)
        t = txns[1]
        assert t.txn_date == date(2026, 5, 2)
        assert t.amount == Decimal("800.00")
        assert t.balance == Decimal("1300.00")

    def test_page_footer_not_treated_as_continuation(self):
        txns = _extract_transactions(_LINES)
        assert all("Page 3 of 7" not in t.description_raw for t in txns)

    def test_repeated_page_header_not_added_to_prior_transaction(self):
        lines = [
            "Statement for account no. X for the period from 01-05-2026 to 31-05-2026",
            "Date Transaction details Chq no. Withdrawal Deposits Balance",
            "01-05-2026 COFFEE SHOP 100.00 0.00 900.00",
            "Page 2 of 2",
            "Statement for account no. X for the period from 01-05-2026 to 31-05-2026",
            "Date Transaction details Chq no. Withdrawal Deposits Balance",
            "Opening Balance 1,000.00",
            "02-05-2026 SALARY 0.00 100.00 1000.00",
            "Closing Balance 1000.00",
        ]
        txns = _extract_transactions(lines)
        assert txns[0].description_raw == "COFFEE SHOP"

    def test_stops_at_closing_balance(self):
        # "Total 800.00 500.00" and the Deposit(s) section after "Closing
        # Balance" must not be mistaken for more savings transactions.
        txns = _extract_transactions(_LINES)
        assert len(txns) == 2

    def test_ignores_lines_before_section_start(self):
        lines_without_section = [
            line for line in _LINES if not line.startswith("Statement for account no.")
        ]
        assert _extract_transactions(lines_without_section) == []

    def test_zero_zero_row_is_skipped(self):
        lines = [
            "Statement for account no. XXXXXXXXXXX0129 for the period from 01-05-2026 to 31-05-2026",
            "Date Transaction details Chq no. Withdrawal Deposits Balance",
            "01-05-2026 NO-OP ROW 0.00 0.00 1,000.00",
            "Closing Balance 1,000.00",
        ]
        assert _extract_transactions(lines) == []

    def test_no_section_returns_empty(self):
        assert _extract_transactions(["just some random text", "no markers here"]) == []
