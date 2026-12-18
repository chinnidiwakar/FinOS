"""Unit tests for cross-source deduplication authority, ref normalization, and gap-filling."""

from datetime import date, time
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from api.models.transactions import TxnType
from api.services.matcher import (
    Candidate,
    _authority,
    _normalize_ref,
    _parse_forex_tag,
    _ref_match,
    match_or_insert,
)


def test_authority_hierarchy():
    assert _authority("manual") > _authority("statement") > _authority("email") > _authority("sms")


def test_normalize_ref_strips_punctuation_and_uppercases():
    assert _normalize_ref(" upi-515430746283 ") == "UPI515430746283"
    assert _normalize_ref("0000jt4j5waas") == "0000JT4J5WAAS"
    assert _normalize_ref("   ") is None
    assert _normalize_ref(None) is None


def test_ref_match_prefix_for_truncated_alert_refs():
    assert _ref_match("0000JT4J5WAAS", "0000JT4J5WAAS8AIYI260901320352") is True
    assert _ref_match("12345", "123456789012") is False


@pytest.mark.asyncio
async def test_email_upgrades_provisional_sms_and_preserves_time():
    acct = uuid4()
    pid = uuid4()
    existing = SimpleNamespace(
        id=uuid4(),
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 1),
        txn_time=time(10, 34, 59),
        amount=Decimal("-500.00"),
        fx_currency=None,
        fx_amount=None,
        fx_inr_amount=None,
        txn_type=TxnType.standard,
        description_raw="Rs.500 debited via UPI",
        merchant_clean="swiggy@icici",
        source="sms",
        txn_ref="515430746283",
        is_pending=True,
        confidence="provisional",
        user_category=None,
        observation_count=1,
        source_row_hash="old_hash",
    )

    res = MagicMock()
    res.scalars.return_value = [existing]
    session = AsyncMock()
    session.execute.return_value = res

    cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 1),
        amount=Decimal("-500.00"),
        description_raw="Rs.500.00 debited from HDFC Bank Credit Card to Swiggy",
        source="email",
        txn_ref="515430746283",
        merchant_clean="Swiggy",
        txn_time=None,
    )

    txn_id, status = await match_or_insert(session, cand)
    assert status == "merged"
    assert txn_id == existing.id
    assert existing.source == "email"
    assert existing.is_pending is False
    assert existing.confidence == "confirmed"
    assert existing.txn_time == time(10, 34, 59)  # preserved from SMS
    assert existing.merchant_clean == "Swiggy"     # upgraded over raw VPA
    assert existing.observation_count == 2


@pytest.mark.asyncio
async def test_statement_upgrades_truncated_ref_and_sms_fills_time():
    acct = uuid4()
    pid = uuid4()
    existing = SimpleNamespace(
        id=uuid4(),
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 1),
        txn_time=None,
        amount=Decimal("-1000.00"),
        fx_currency=None,
        fx_amount=None,
        fx_inr_amount=None,
        txn_type=TxnType.standard,
        description_raw="ACH alert",
        merchant_clean=None,
        source="email",
        txn_ref="0000JT4J5WAAS",
        is_pending=False,
        confidence="confirmed",
        user_category=None,
        observation_count=1,
        source_row_hash="old_hash",
    )

    res = MagicMock()
    res.scalars.return_value = [existing]
    session = AsyncMock()
    session.execute.return_value = res

    stmt_cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 1),
        amount=Decimal("-1000.00"),
        description_raw="ACH-DR-Groww-0000JT4J5WAAS8AIYI260901320352-UTIB7",
        source="statement",
        txn_type=TxnType.investment,
        txn_ref="0000JT4J5WAAS8AIYI260901320352",
    )
    _, status = await match_or_insert(session, stmt_cand)
    assert status == "merged"
    assert existing.txn_ref == "0000JT4J5WAAS8AIYI260901320352"
    assert existing.txn_type == TxnType.investment

    sms_cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 1),
        amount=Decimal("-1000.00"),
        description_raw="Rs 1000 debited",
        source="sms",
        txn_ref="0000JT4J5WAAS8AIYI260901320352",
        merchant_clean="Groww",
        txn_time=time(9, 15, 0),
    )
    _, status2 = await match_or_insert(session, sms_cand)
    assert status2 == "duplicate"
    assert existing.txn_time == time(9, 15, 0)
    assert existing.merchant_clean == "Groww"
    assert existing.observation_count == 3


def test_parse_forex_tag():
    assert _parse_forex_tag("USD 2.00") == ("USD", Decimal("2.00"))
    assert _parse_forex_tag("USD 1,234.56") == ("USD", Decimal("1234.56"))
    assert _parse_forex_tag("garbage") is None
    assert _parse_forex_tag(None) is None


def _pending_fx(acct, pid, *, source, desc, merchant, txn_date=date(2026, 12, 17)):
    return SimpleNamespace(
        id=uuid4(),
        account_id=acct,
        person_id=pid,
        txn_date=txn_date,
        txn_time=None,
        amount=Decimal("0.00"),
        fx_currency=None,
        fx_amount=None,
        fx_inr_amount=None,
        txn_type=TxnType.standard,
        description_raw=desc,
        merchant_clean=merchant,
        source=source,
        txn_ref=None,
        is_pending=True,
        confidence="provisional",
        user_category=None,
        observation_count=1,
        source_row_hash=f"hash-{source}",
    )


def _session_returning(rows):
    res = MagicMock()
    res.scalars.return_value = rows
    session = AsyncMock()
    session.execute.return_value = res
    return session


async def test_sms_and_email_forex_alerts_merge():
    """The exact observed case: SMS + email for one USD swipe on the same card/day."""
    acct, pid = uuid4(), uuid4()
    sms_row = _pending_fx(
        acct, pid,
        source="sms",
        desc="[USD 2.00] spent on YES BANK Card X6109 @CW LABS",
        merchant="CW LABS",
    )
    session = _session_returning([sms_row])

    cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 17),
        amount=Decimal("0.00"),
        description_raw="[USD 2.00] CW LABS PVT LTD - YES BANK CC ••6109",
        source="email",
        merchant_clean="CW LABS PVT LTD",
    )
    txn_id, status = await match_or_insert(session, cand)
    assert status == "merged"          # email outranks provisional sms
    assert txn_id == sms_row.id
    assert sms_row.source == "email"
    # The INR amount is still unknown, so the row stays pending/provisional
    # rather than looking like a confirmed ₹0 transaction.
    assert sms_row.is_pending is True
    assert sms_row.confidence == "provisional"
    assert sms_row.observation_count == 2


async def test_forex_alert_different_amount_does_not_merge():
    acct, pid = uuid4(), uuid4()
    other = _pending_fx(
        acct, pid,
        source="sms",
        desc="[USD 9.99] spent on YES BANK Card X6109 @SOME STORE",
        merchant="SOME STORE",
    )
    session = _session_returning([other])
    cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 17),
        amount=Decimal("0.00"),
        description_raw="[USD 2.00] CW LABS PVT LTD - YES BANK CC ••6109",
        source="email",
        merchant_clean="CW LABS PVT LTD",
    )
    _, status = await match_or_insert(session, cand)
    assert status == "inserted"


async def test_forex_alert_same_amount_different_merchant_does_not_merge():
    acct, pid = uuid4(), uuid4()
    other = _pending_fx(
        acct, pid,
        source="sms",
        desc="[USD 2.00] spent on YES BANK Card X6109 @ANOTHER SHOP",
        merchant="ANOTHER SHOP",
    )
    session = _session_returning([other])
    cand = Candidate(
        account_id=acct,
        person_id=pid,
        txn_date=date(2026, 12, 17),
        amount=Decimal("0.00"),
        description_raw="[USD 2.00] CW LABS PVT LTD - YES BANK CC ••6109",
        source="email",
        merchant_clean="CW LABS PVT LTD",
    )
    _, status = await match_or_insert(session, cand)
    assert status == "inserted"
