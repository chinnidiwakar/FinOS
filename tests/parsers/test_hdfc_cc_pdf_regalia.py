"""Unit tests for HDFC CC PDF inline + C credit vs rewards + C debit disambiguation."""

from datetime import date
from decimal import Decimal

from api.models.transactions import TxnType
from parsers.hdfc_cc_pdf import _extract_txns_from_text

_SAMPLE_REGALIA_TEXT = """
DATE & TIME    TRANSACTION DESCRIPTION                 REWARDS      AMOUNT PI
03/11/2026| 13:54 BPPY PYMT DP216307PGO2FG6JZPKG (Ref# 726278606119100) + C 19,656.00 l
05/11/2026| 00:00 AGGREGATOR(cid:1)EMI(cid:1)-(cid:1)OFFUS(cid:1)CREDIT - 510 + C 20,409.63 l
09/11/2026| 11:34 EMI OLIVAHYDERABAD                    + 60        C 2,535.00 l
04/11/2026| 12:04 AVENUE SUPERMARTS LTDVISHAKAPATNA                  C 940.33 l
"""


def test_hdfc_cc_inline_credits_vs_rewards_debits():
    txns = _extract_txns_from_text(_SAMPLE_REGALIA_TEXT)
    assert len(txns) == 4

    # + C 19,656.00 BPPY PYMT -> positive cc_payment
    assert txns[0].txn_date == date(2026, 11, 3)
    assert txns[0].amount == Decimal("19656.00")
    assert txns[0].extra["txn_type"] == TxnType.cc_payment

    # + C 20,409.63 OFFUS CREDIT -> positive refund (with rewards - 510 stripped)
    assert txns[1].txn_date == date(2026, 11, 5)
    assert txns[1].amount == Decimal("20409.63")
    assert txns[1].extra["txn_type"] == TxnType.refund
    assert txns[1].description_raw == "AGGREGATOR EMI - OFFUS CREDIT"

    # + 60 in Rewards column, C 2,535.00 -> negative standard debit
    assert txns[2].txn_date == date(2026, 11, 9)
    assert txns[2].amount == Decimal("-2535.00")
    assert txns[2].extra["txn_type"] == TxnType.standard
    assert txns[2].description_raw == "EMI OLIVAHYDERABAD"

    assert txns[3].amount == Decimal("-940.33")
    assert txns[3].extra["txn_type"] == TxnType.standard
