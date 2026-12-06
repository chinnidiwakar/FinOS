"""
SBI Card credit-card PDF statement parser tests.

Synthetic text fixtures only — the real statements in sensdata/ are gitignored
and never committed. The layout below mirrors a verified PULSE / Cashback
statement page 1 (see parsers/sbi_card_pdf.py docstring).
"""

from datetime import date
from decimal import Decimal

from api.models.transactions import TxnType
from api.services.statement_password import candidate_passwords
from parsers.sbi_card_pdf import (
    _extract_summary,
    _extract_transactions,
    _parse_row,
)

_PAGE1_PULSE = """\
GSTIN of SBI Card : 06AAECS5981K1ZV Stmt/Debit Note/Credit Note/Tax Invoice (ORIGINAL FOR RECIPIENT)
TEST USER Credit Card Number
XXXX XXXX XXXX XX83
*Total Amount Due ( ` )
3,062.00
PLACE OF SUPPLY : TEL/36/TELANGANA
**Minimum Amount Due( ` )
STMT No. : I26110479462
CKYC No. : 20057350475719 200.00
Pay Now
Credit Limit( ` ) (including cash) Cash Limit( ` )(as part of credit limit) Statement Date
3,13,000.00 93,900.00 04 Nov 2026
Available Credit Limit ( ` ) Available Cash Limit ( ` ) Payment Due Date
3,08,806.45 93,900.00 24 Nov 2026
ACCOUNT SUMMARY
Date Transaction Details Amount ( ` )
for Statement Period: 05 Oct 26 to 04 Nov 26
TRANSACTIONS FOR TEST USER
07 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN (Pay in EMIs) 5,448.10 D
09 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN 5,399.10 C
10 Oct 26 AMAZON PAY INDIA PR Bangalore IN 99.00 C
Transactions highlighted in grey color, if any, do not form part of Purchases & Other Debits.
C=Credit ; D=Debit; EN=Encash; FP=Flexipay; EMD=Easy Money Draft; BT=Balance Transfer.
"""

_PAGE1_PAID_OFF = """\
GSTIN of SBI Card : 06AAECS5981K1ZV
TEST USER Credit Card Number
XXXX XXXX XXXX XX83
*Total Amount Due ( ` )
0.00
**Minimum Amount Due( ` )
STMT No. : I26120483069
CKYC No. : 20057350475719 0.00
Credit Limit( ` ) (including cash) Cash Limit( ` )(as part of credit limit) Statement Date
3,13,000.00 93,900.00 04 Dec 2026
Available Credit Limit ( ` ) Available Cash Limit ( ` ) Payment Due Date
3,11,892.45 93,900.00 NO PAYMENT REQUIRED
Date Transaction Details Amount ( ` )
for Statement Period: 05 Nov 26 to 04 Dec 26
22 Nov 26 PAYMENT RECEIVED 000DP216326RZNWX838CZ83 3,062.00 C
Transactions highlighted in grey color, if any, do not form part of Purchases & Other Debits.
"""

# Cashback layout: credit rows precede the "TRANSACTIONS FOR" heading.
_PAGE1_CASHBACK = """\
GSTIN of SBI Card : 06AAECS5981K1ZV
TEST USER Credit Card Number
XXXX XXXX XXXX XX74
*Total Amount Due ( ` )
1,108.00
**Minimum Amount Due( ` )
STMT No. : A26120399034
CKYC No. : 20057350475719 200.00
Credit Limit( ` ) (including cash) Cash Limit( ` )(as part of credit limit) Statement Date
3,13,000.00 93,900.00 04 Dec 2026
Available Credit Limit ( ` ) Available Cash Limit ( ` ) Payment Due Date
3,11,892.45 93,900.00 24 Dec 2026
Date Transaction Details Amount ( ` )
for Statement Period: 05 Nov 26 to 04 Dec 26
04 Nov 26 CARD CASHBACK CREDIT 55.00 C
22 Nov 26 PAYMENT RECEIVED 000DP216326HL86JZP92AQH 1,132.00 C
TRANSACTIONS FOR TEST USER
13 Nov 26 Swiggy Instamart BENGALURU IN 903.00 D
26 Nov 26 SWIGGY INSTAMART PR Bangalore IN 260.00 D
Transactions highlighted in grey color, if any, do not form part of Purchases & Other Debits.
"""


# ── Single-row parsing ──────────────────────────────────────────────────────

class TestParseRow:
    def test_debit_is_negative(self):
        t = _parse_row("07 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN 5,448.10 D")
        assert t.txn_date == date(2026, 10, 7)
        assert t.amount == Decimal("-5448.10")
        assert t.extra["txn_type"] == TxnType.standard

    def test_credit_is_positive_refund(self):
        t = _parse_row("09 Oct 26 AMAZON PAY INDIA PRIVA Bangalore IN 5,399.10 C")
        assert t.amount == Decimal("5399.10")
        assert t.extra["txn_type"] == TxnType.refund

    def test_payment_row_is_cc_payment(self):
        t = _parse_row("22 Nov 26 PAYMENT RECEIVED 000DP216326RZNWX838CZ83 3,062.00 C")
        assert t.amount == Decimal("3062.00")
        assert t.extra["txn_type"] == TxnType.cc_payment

    def test_non_transaction_line_ignored(self):
        assert _parse_row("C=Credit ; D=Debit") is None
        assert _parse_row("Date Transaction Details Amount ( ` )") is None


# ── Transaction block extraction ────────────────────────────────────────────

class TestExtractTransactions:
    def test_pulse_rows(self):
        txns = _extract_transactions([_PAGE1_PULSE])
        assert len(txns) == 3
        assert txns[0].amount == Decimal("-5448.10")

    def test_cashback_rows_before_heading_included(self):
        txns = _extract_transactions([_PAGE1_CASHBACK])
        assert len(txns) == 4
        descs = [t.description_raw for t in txns]
        assert "CARD CASHBACK CREDIT" in descs
        # the "TRANSACTIONS FOR ..." heading must NOT be glued onto a description
        assert not any("TRANSACTIONS FOR" in d for d in descs)

    def test_footer_stops_the_block(self):
        page = _PAGE1_PULSE + "\n01 Jan 27 FAKE PURCHASE 100.00 D\n"
        txns = _extract_transactions([page])
        assert all(t.txn_date < date(2027, 1, 1) for t in txns)


# ── Summary extraction ──────────────────────────────────────────────────────

class TestSummary:
    def test_pulse_summary(self):
        s = _extract_summary([_PAGE1_PULSE])
        assert s is not None
        assert s.total_due == Decimal("3062.00")
        assert s.min_due == Decimal("200.00")
        assert s.due_date == date(2026, 11, 24)
        assert s.statement_date == date(2026, 11, 4)
        assert s.statement_period == "05 Oct 26 to 04 Nov 26"

    def test_paid_off_card_has_zero_balance_no_bill(self):
        s = _extract_summary([_PAGE1_PAID_OFF])
        # A zero-balance statement still yields a summary (0 due, no due date)
        # so a card's stale balance gets corrected to 0.
        assert s is not None
        assert s.total_due == Decimal("0.00")
        assert s.due_date is None

    def test_cashback_summary(self):
        s = _extract_summary([_PAGE1_CASHBACK])
        assert s.total_due == Decimal("1108.00")
        assert s.min_due == Decimal("200.00")
        assert s.due_date == date(2026, 12, 24)

    def test_empty_text_returns_none(self):
        assert _extract_summary(["nothing here"]) is None


# ── Password derivation ─────────────────────────────────────────────────────

class TestPassword:
    def test_sbi_ddmmyyyy_plus_last4_first(self):
        # DOB 1990-03-15 + last4 5172 → "15031990" + "5172"
        pws = candidate_passwords("sbi card", "", date(1990, 3, 15), "5172")
        assert pws[0] == "150319905172"
        assert len(pws) == len(set(pws))

    def test_sbi_without_name_still_derives(self):
        pws = candidate_passwords("sbi card", "", date(1990, 3, 15), "5172")
        assert pws  # name is not required for SBI

    def test_sbi_handles_missing_last4(self):
        pws = candidate_passwords("sbi", "", date(1990, 3, 15), None)
        assert pws and all(isinstance(p, str) for p in pws)

    def test_sbi_handles_missing_dob(self):
        pws = candidate_passwords("sbi", "", None, "5172")
        assert pws and all(isinstance(p, str) for p in pws)

    def test_override_password_wins(self):
        pws = candidate_passwords(
            "sbi card", "", date(1990, 3, 15), "5172",
            override={"password": "manual-pw"},
        )
        assert pws[0] == "manual-pw"

    def test_non_sbi_still_requires_a_name(self):
        assert candidate_passwords("axis", "", date(1990, 3, 15), "1234") == []


# ── Guard against cross-parser collisions (pure-python, no PDF needed) ──────

def test_savings_and_cc_detect_markers_are_disjoint():
    from parsers.sbi_card_pdf import _DETECT_MARKERS
    from parsers.sbi_savings_pdf import _SBI_MARKERS
    assert not ({m.lower() for m in _SBI_MARKERS} & set(_DETECT_MARKERS))
