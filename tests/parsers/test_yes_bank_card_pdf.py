"""
YES BANK Credit Card (Uni & Uni RuPay) PDF statement parser tests.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from api.models.transactions import TxnType
from api.services.parser_registry import PARSERS
from api.services.statement_password import candidate_passwords
from parsers.base import BaseParser
from parsers.yes_bank_card_pdf import (
    YesBankCardPDFParser,
    _extract_summary,
    _extract_transactions,
    _parse_row,
)

_PAGE1_UNI_RUPAY = """\
Credit Card Statement
YES BANK Uni RuPay
Overview Statement Summary
Statement for YES BANK Card Number 3561XXXXXXXX5236
Previous Balance :
Rs. 1,167.00 Dr
Statement Period: Credit Limit:
17/10/2026 To 16/11/2026 Rs. 4,60,000.00
Current Purchases / Cash Advance
Available Credit Limit: & Other Charges :
Statement Date : 16/11/2026
Rs. 4,57,346.78 Rs. 2,654.47 Dr
Total Amount Due: Cash Limit:
Payment & Credits Received :
Rs. 2,653.22 Rs. 1,38,000.00
Rs. 1,168.25 Cr
Minimum Amount Due: Available Cash Limit:
Rs. 200.00 Rs. 1,38,000.00
Payment Due Date: 06/12/2026 YES ONLINE Other Mode
Statement Details
Date Transaction Details Merchant Category Amount (Rs.)
18/10/2026 UPI_MEET CHICKEN SHOP IND - Ref No: RT262910384006060000132 Retail Outlet Services 1,000.00 Dr
03/11/2026 PAYMENT RECEIVED BBPS - Ref No: 09999999981103003431113 1,167.00 Cr
UPI Fuel Surcharge -729489043782-110526 - Ref No: Service Stations ( with or
05/11/2026 1.47 Dr
09999999981105029397525 without ancillary services)
05/11/2026 FUEL SURCHARGE WAIVER - Ref No: 19999999981105999901104 1.25 Cr
------------------End of the Statement------------------
"""


class TestParseRow:
    def test_debit_is_negative(self):
        t = _parse_row(
            "18/10/2026 UPI_MEET CHICKEN SHOP IND - Ref No: RT262910384006060000132 Retail Outlet Services 1,000.00 Dr"
        )
        assert t is not None
        assert t.txn_date == date(2026, 10, 18)
        assert t.amount == Decimal("-1000.00")
        assert t.extra["txn_type"] == TxnType.standard

    def test_payment_is_positive_cc_payment(self):
        t = _parse_row(
            "03/11/2026 PAYMENT RECEIVED BBPS - Ref No: 09999999981103003431113 1,167.00 Cr"
        )
        assert t is not None
        assert t.amount == Decimal("1167.00")
        assert t.extra["txn_type"] == TxnType.cc_payment

    def test_waiver_is_positive_refund(self):
        t = _parse_row(
            "05/11/2026 FUEL SURCHARGE WAIVER - Ref No: 19999999981105999901104 1.25 Cr"
        )
        assert t is not None
        assert t.amount == Decimal("1.25")
        assert t.extra["txn_type"] == TxnType.refund


class TestExtractTransactionsAndSummary:
    def test_extract_transactions(self):
        txns = _extract_transactions([_PAGE1_UNI_RUPAY])
        assert len(txns) == 4
        assert txns[2].amount == Decimal("-1.47")
        assert "UPI Fuel Surcharge" in txns[2].description_raw

    def test_extract_summary(self):
        s = _extract_summary([_PAGE1_UNI_RUPAY])
        assert s is not None
        assert s.total_due == Decimal("2653.22")
        assert s.min_due == Decimal("200.00")
        assert s.statement_date == date(2026, 11, 16)
        assert s.due_date == date(2026, 12, 6)
        assert s.statement_period == "17/10/2026 to 16/11/2026"
        assert s.last4 == "5236"


def test_yes_bank_password_candidates():
    pwds = candidate_passwords("YES Bank", "", date(1984, 8, 1), None)
    assert pwds[0] == "01081984"


def test_yes_bank_parser_metadata_and_statement_balance():
    assert YesBankCardPDFParser.bank_name == "Yes Bank"
    parser = YesBankCardPDFParser()
    with patch.object(parser, "_pages_text", return_value=[_PAGE1_UNI_RUPAY]):
        assert parser.statement_balance(Path("dummy.pdf")) == (
            Decimal("2653.22"),
            date(2026, 11, 16),
        )


def test_all_cc_parsers_define_bank_name_and_balance_hooks():
    cc_parsers = [cls for cls in PARSERS if cls.account_type == "credit_card"]
    assert cc_parsers
    for cls in cc_parsers:
        assert cls.bank_name, f"{cls.__name__} must set bank_name"
        assert cls.statement_summary is not BaseParser.statement_summary, (
            f"{cls.__name__} must override statement_summary()"
        )
        assert cls.statement_balance is not BaseParser.statement_balance, (
            f"{cls.__name__} must override statement_balance()"
        )
