"""
Tests for the Kotak Mahindra Bank savings account PDF parser.

Unit tests validate the pure line-processing core (_extract_transactions,
_account_summary, _parse_date, _parse_amount) using plain Python strings —
no file I/O required, and no real statement fixture is checked in (would
leak a real person's bank data). Lines below mirror the real layout's shape
with fabricated values.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

from parsers.kotak_savings_pdf import (
    KotakSavingsPDFParser,
    _account_summary,
    _extract_transactions,
    _parse_amount,
    _parse_date,
)

# ── _parse_date ───────────────────────────────────────────────────────────────

class TestParseDate:
    def test_standard(self):         assert _parse_date("08 Apr 2025") == date(2025, 4, 8)
    def test_with_spaces(self):      assert _parse_date("  14 Apr 2025  ") == date(2025, 4, 14)
    def test_none_on_empty(self):    assert _parse_date("") is None
    def test_none_on_garbage(self):  assert _parse_date("not-a-date") is None
    def test_full_month_name_rejected(self): assert _parse_date("01 April 2025") is None


# ── _parse_amount ─────────────────────────────────────────────────────────────

class TestParseAmount:
    def test_integer(self):          assert _parse_amount("150000") == Decimal("150000")
    def test_with_decimals(self):    assert _parse_amount("4509.77") == Decimal("4509.77")
    def test_with_commas(self):      assert _parse_amount("1,00,000.00") == Decimal("100000.00")
    def test_none_on_empty(self):    assert _parse_amount("") is None
    def test_none_on_none(self):     assert _parse_amount(None) is None
    def test_none_on_garbage(self):  assert _parse_amount("abc") is None


# ── _account_summary ───────────────────────────────────────────────────────────

class TestAccountSummary:
    def test_extracts_opening_and_closing(self):
        text = (
            "Account Summary :-\n"
            "Particulars Opening Balance Closing Balance\n"
            "Savings Account (SA): 5,002.70 9,897.60\n"
        )
        assert _account_summary(text) == (Decimal("5002.70"), Decimal("9897.60"))

    def test_none_when_absent(self):
        assert _account_summary("no summary here") is None


# ── _extract_transactions ──────────────────────────────────────────────────────
# Mirrors the real multi-page layout's shape: a row-number + date anchor,
# exactly one trailing amount before the running balance, and wrapped
# narration on a following line with no leading row number.

_TEXT = (
    "# Date Description Chq/Ref. No. Withdrawal (Dr.) Deposit (Cr.) Balance\n"
    "- - Opening Balance - - - 1,000.00\n"
    "1 08 Apr 2025 UPI/SOME PAYEE/546434637293/Paid via UPI-509890015968 70.00 930.00\n"
    "SuperM\n"
    "2 09 Apr 2025 UPI/ANOTHER PAYEE/250296001995/Payment UPI-509916880163 500.00 1,430.00\n"
    "from Ph\n"
)


class TestExtractTransactions:
    def test_finds_both_transactions(self):
        txns = _extract_transactions(_TEXT, Decimal("1000.00"))
        assert len(txns) == 2

    def test_debit_row_with_wrapped_narration(self):
        txns = _extract_transactions(_TEXT, Decimal("1000.00"))
        t = txns[0]
        assert t.txn_date == date(2025, 4, 8)
        assert t.amount == Decimal("-70.00")
        assert t.balance == Decimal("930.00")
        assert "SOME PAYEE" in t.description_raw
        assert "SuperM" in t.description_raw  # wrapped continuation joined in

    def test_credit_row_inferred_from_balance_delta(self):
        # Balance rose by exactly the trailing amount → must be a credit,
        # even though the row has no separate debit/credit column at all.
        txns = _extract_transactions(_TEXT, Decimal("1000.00"))
        t = txns[1]
        assert t.txn_date == date(2025, 4, 9)
        assert t.amount == Decimal("500.00")
        assert t.balance == Decimal("1430.00")

    def test_multi_page_continuation_has_no_header(self):
        # A later page repeats no header at all — row numbers just keep
        # going. Must not require re-detecting a table header per page.
        text = _TEXT + "3 10 Apr 2025 UPI/THIRD PAYEE/999999999/Paid via UPI-1 30.00 1,400.00\n"
        txns = _extract_transactions(text, Decimal("1000.00"))
        assert len(txns) == 3
        assert txns[2].amount == Decimal("-30.00")

    def test_footer_disclaimer_does_not_corrupt_last_row(self):
        # The final row's block has no next row-start to bound it, so it
        # must stop at the Account Summary marker instead of swallowing
        # decimal-looking numbers from disclaimer text.
        text = _TEXT + (
            "Account Summary :-\n"
            "Particulars Opening Balance Closing Balance\n"
            "Savings Account (SA): 1,000.00 1,430.00\n"
            "Deposits of up to 5,00,000 per depositor are insured.\n"
        )
        txns = _extract_transactions(text, Decimal("1000.00"))
        assert len(txns) == 2
        assert txns[1].balance == Decimal("1430.00")

    def test_no_rows_returns_empty(self):
        assert _extract_transactions("nothing here", Decimal("0")) == []

    def test_page_break_customer_name_not_leaked_into_description(self):
        # Every page break reprints "<Customer Name>\nAccount No.<...>\n
        # Account Statement<...>" — the name line isn't independently
        # recognizable (no fixed marker), only its position right before
        # "Account No." gives it away.
        text = (
            _TEXT[: _TEXT.index("2 09 Apr")]
            + "Some Customer Name\n"
            + "Account No.1234567890\n"
            + "Account Statement01 Apr 2025 - 31 Mar 2026\n"
            + _TEXT[_TEXT.index("2 09 Apr"):]
        )
        txns = _extract_transactions(text, Decimal("1000.00"))
        assert len(txns) == 2
        assert "Some Customer Name" not in txns[0].description_raw
        assert "Some Customer Name" not in txns[1].description_raw


# ── detect() ──────────────────────────────────────────────────────────────────

class TestDetect:
    def test_false_for_non_pdf(self, tmp_path: Path):
        f = tmp_path / "statement.csv"
        f.write_text("not a pdf")
        assert KotakSavingsPDFParser.detect(f) is False

    def test_false_for_garbage_pdf(self, tmp_path: Path):
        f = tmp_path / "statement.pdf"
        f.write_bytes(b"not a pdf")
        assert KotakSavingsPDFParser.detect(f) is False
