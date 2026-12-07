"""
Cross-source matcher tests — the critical path for ledger accuracy.

Covers the scenarios from the dedup design doc §13:
  - cross-source merge (SMS provisional → statement confirms)
  - order independence (statement first, SMS after)
  - direction gate (debit + credit never merge)
  - true duplicate preservation (same amount, distinct refs)
  - idempotency (identical statement row twice)
  - Tier-1 ambiguity (two identical amounts → don't merge)
  - user_category preserved through a merge
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction
from api.services.matcher import Candidate, match_or_insert

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def account(db_session):
    """A person + savings holding to attach transactions to."""
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "918010061390129"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def _count(db, account_id):
    r = await db.execute(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
    )
    return r.scalar_one()


def _cand(holding, person, **kw):
    base = dict(
        account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 1), amount=Decimal("-2000.00"),
        description_raw="UPI payment", source="sms",
    )
    base.update(kw)
    return Candidate(**base)


# ── Cross-source merge ────────────────────────────────────────────────────────

async def test_sms_then_statement_merges_to_one(db_session, account):
    person, holding = account
    # SMS arrives first → provisional
    sid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="sms", txn_ref="533766532521",
        amount=Decimal("-2000.00"), description_raw="UPI/Swiggy",
    ))
    await db_session.commit()
    assert s1 == "inserted"

    # Statement arrives with SAME ref → should merge, not duplicate
    cid, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref="533766532521",
        amount=Decimal("-2000.00"), description_raw="UPI/P2M/533766532521/Swiggy",
    ))
    await db_session.commit()

    assert s2 == "merged"
    assert cid == sid                       # same canonical row upgraded in place
    assert await _count(db_session, holding.id) == 1

    txn = await db_session.get(Transaction, cid)
    assert txn.confidence == "confirmed"
    assert txn.is_pending is False
    assert txn.observation_count == 2
    assert txn.source == "statement"


async def test_statement_then_sms_marks_duplicate(db_session, account):
    person, holding = account
    # Statement first (e.g. backfill) → confirmed
    cid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref="757170286035",
        amount=Decimal("-4000.00"),
    ))
    await db_session.commit()
    assert s1 == "inserted"

    # SMS arrives later for the same event → duplicate, no new row, no downgrade
    did, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="sms", txn_ref="757170286035",
        amount=Decimal("-4000.00"),
    ))
    await db_session.commit()

    assert s2 == "duplicate"
    assert did == cid
    assert await _count(db_session, holding.id) == 1
    txn = await db_session.get(Transaction, cid)
    assert txn.confidence == "confirmed"          # not downgraded by the SMS
    assert txn.observation_count == 2


async def test_duplicate_branch_enriches_empty_fields_from_less_authoritative_source(db_session, account):
    """
    A statement row with no txn_time/merchant_clean/txn_ref (statements never
    carry time-of-day, and this one arrived with no ref either) still benefits
    from a later same-event SMS/email that DOES carry that data — even though
    the SMS isn't authoritative enough to "merge" (overwrite content fields).
    """
    from datetime import time
    person, holding = account

    cid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", amount=Decimal("-750.00"),
        txn_ref=None, merchant_clean=None, txn_time=None,
    ))
    await db_session.commit()
    assert s1 == "inserted"

    did, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-750.00"),
        txn_ref="998877665544", merchant_clean="Swiggy", txn_time=time(14, 30),
    ))
    await db_session.commit()

    assert s2 == "duplicate"
    assert did == cid
    txn = await db_session.get(Transaction, cid)
    # Enriched from the incoming (less-authoritative) candidate...
    assert txn.txn_ref == "998877665544"
    assert txn.merchant_clean == "Swiggy"
    assert txn.txn_time == time(14, 30)
    # ...but authoritative content stayed exactly what the statement said.
    assert txn.source == "statement"
    assert txn.amount == Decimal("-750.00")


async def test_duplicate_branch_never_overwrites_existing_non_empty_fields(db_session, account):
    """
    Enrichment only fills genuinely-empty fields — never clobbers a real
    value. Uses a shared txn_ref so the two candidates deterministically
    match as the same event (Tier-0); two DIFFERENT non-empty refs would
    never match at all — Tier-1 explicitly refuses to merge those as a
    false-merge guard, so that path can't arise here to begin with.
    """
    from datetime import time
    person, holding = account

    cid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", amount=Decimal("-750.00"),
        txn_ref="998877665544", merchant_clean="Original Merchant", txn_time=time(9, 0),
    ))
    await db_session.commit()

    did, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-750.00"),
        txn_ref="998877665544", merchant_clean="Different Merchant", txn_time=time(14, 30),
    ))
    await db_session.commit()

    assert s2 == "duplicate"
    txn = await db_session.get(Transaction, cid)
    assert txn.merchant_clean == "Original Merchant"
    assert txn.txn_time == time(9, 0)


# ── Direction gate ────────────────────────────────────────────────────────────

async def test_debit_and_credit_never_merge(db_session, account):
    person, holding = account
    await match_or_insert(db_session, _cand(
        holding, person, source="statement", amount=Decimal("-1500.00"),
        description_raw="purchase",
    ))
    await db_session.commit()
    # A refund of the same magnitude (opposite sign) must NOT merge
    _, status = await match_or_insert(db_session, _cand(
        holding, person, source="statement", amount=Decimal("1500.00"),
        description_raw="refund",
    ))
    await db_session.commit()
    assert status == "inserted"
    assert await _count(db_session, holding.id) == 2


# ── True duplicates that are not errors ───────────────────────────────────────

async def test_same_amount_distinct_refs_kept_separate(db_session, account):
    person, holding = account
    # Two ₹500 coffees, same day, DISTINCT UPI refs → two real events.
    # Real SMS bodies differ (different merchant names), so descriptions differ.
    await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-500.00"), txn_ref="111111111111",
        description_raw="UPI payment to Starbucks",
    ))
    await db_session.commit()
    _, status = await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-500.00"), txn_ref="222222222222",
        description_raw="UPI payment to Blue Tokai",
    ))
    await db_session.commit()
    # Different refs → Tier 0 keeps them separate
    assert status == "inserted"
    assert await _count(db_session, holding.id) == 2


async def test_tier1_ambiguous_amounts_not_merged(db_session, account):
    person, holding = account
    # Two same-amount, same-day, NO ref rows already exist
    await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-300.00"), txn_ref=None,
        description_raw="coffee A",
    ))
    await db_session.commit()
    await match_or_insert(db_session, _cand(
        holding, person, source="sms", amount=Decimal("-300.00"), txn_ref=None,
        description_raw="coffee B",
    ))
    await db_session.commit()
    # A statement row with no ref and the same amount is now ambiguous (2 candidates)
    # → must NOT merge into either; inserts separately.
    _, status = await match_or_insert(db_session, _cand(
        holding, person, source="statement", amount=Decimal("-300.00"), txn_ref=None,
        description_raw="coffee statement",
    ))
    await db_session.commit()
    assert status == "inserted"
    assert await _count(db_session, holding.id) == 3


async def test_tier1_same_day_disambiguates_recurring_merchant(db_session, account):
    """A recurring merchant (same amount most days) puts several candidates inside
    the wide window, but the incoming alert's *exact* day still has exactly one —
    that one merge should still go through instead of being treated as ambiguous
    (real bug: a daily ₹224 UPI payment never merged with its same-day card alert
    because statement rows from the days before/after fell inside the ±3 day window)."""
    person, holding = account
    for day in (1, 6, 7, 9):
        await match_or_insert(db_session, _cand(
            holding, person, source="statement", txn_ref=None,
            amount=Decimal("-224.00"), description_raw="UPI-MANOJ KUMAR YADAV",
            txn_date=date(2026, 7, day),
        ))
        await db_session.commit()
    assert await _count(db_session, holding.id) == 4

    # The card-alert email for the 7th arrives — 3 statement candidates fall inside
    # its ±3 day window (6th, 7th, 9th), but only the 7th shares its exact date.
    txn_id, status = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref="618807294050",
        amount=Decimal("-224.00"), description_raw="HDFC alert: Paid to q384401516@ybl",
        txn_date=date(2026, 7, 7),
    ))
    await db_session.commit()
    # email is less authoritative than the existing statement row → "duplicate"
    # (matched, no upgrade), but a match is exactly the point: no 5th row inserted.
    assert status == "duplicate"
    assert await _count(db_session, holding.id) == 4

    merged = await db_session.get(Transaction, txn_id)
    assert merged.txn_date == date(2026, 7, 7)
    assert merged.txn_ref == "618807294050"


# ── Idempotency ───────────────────────────────────────────────────────────────

async def test_identical_statement_row_twice_is_noop(db_session, account):
    person, holding = account
    c = _cand(holding, person, source="statement", txn_ref=None,
              amount=Decimal("-750.00"), description_raw="ACH-DR-Maxlife")
    _, s1 = await match_or_insert(db_session, c)
    await db_session.commit()
    _, s2 = await match_or_insert(db_session, c)
    await db_session.commit()
    assert s1 == "inserted"
    assert s2 == "duplicate"
    assert await _count(db_session, holding.id) == 1


# ── Email source dedup ────────────────────────────────────────────────────────

async def test_email_then_statement_merges(db_session, account):
    """email alert (no ref, card swipe) → statement → single confirmed row."""
    person, holding = account
    eid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref=None,
        amount=Decimal("-1039.00"), description_raw="Blinkit purchase CC5184",
    ))
    await db_session.commit()
    assert s1 == "inserted"

    cid, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=None,
        amount=Decimal("-1039.00"), description_raw="POS BLINKIT TECHNOLOGIES",
    ))
    await db_session.commit()
    assert s2 == "merged"
    assert cid == eid
    assert await _count(db_session, holding.id) == 1
    txn = await db_session.get(Transaction, cid)
    assert txn.confidence == "confirmed"
    assert txn.observation_count == 2


async def test_email_with_ref_then_statement_merges_tier0(db_session, account):
    """email with UPI ref → statement with same ref → Tier-0 merge."""
    person, holding = account
    eid, _ = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref="615512559581",
        amount=Decimal("-40.00"),
    ))
    await db_session.commit()

    cid, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref="615512559581",
        amount=Decimal("-40.00"), description_raw="UPI/P2M/615512559581/PaytmMerchant",
    ))
    await db_session.commit()
    assert s2 == "merged"
    assert cid == eid


async def test_sms_then_email_then_statement_single_row(db_session, account):
    """Three sources on one event → one row, observation_count == 3."""
    person, holding = account
    ref = "777123456789"
    sid, _ = await match_or_insert(db_session, _cand(
        holding, person, source="sms", txn_ref=ref, amount=Decimal("-500.00"),
    ))
    await db_session.commit()

    _, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref=ref, amount=Decimal("-500.00"),
    ))
    await db_session.commit()

    _, s3 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=ref, amount=Decimal("-500.00"),
    ))
    await db_session.commit()

    assert await _count(db_session, holding.id) == 1
    txn = await db_session.get(Transaction, sid)
    assert txn.observation_count == 3
    assert txn.confidence == "confirmed"


async def test_two_distinct_email_swipes_same_amount_not_merged(db_session, account):
    """Two different card purchases for the same amount stay as two rows."""
    person, holding = account
    await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref=None,
        amount=Decimal("-200.00"), description_raw="Coffee shop A",
    ))
    await db_session.commit()
    await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref=None,
        amount=Decimal("-200.00"), description_raw="Coffee shop B",
        txn_date=date(2026, 4, 1),
    ))
    await db_session.commit()
    # both from same source → never Tier-1 merge (cross-source only rule)
    assert await _count(db_session, holding.id) == 2


async def test_statement_to_statement_never_tier1_merges(db_session, account):
    """Two statement rows same amount → never fuzzy-merge (Tier-1 is sms/email only)."""
    person, holding = account
    await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=None,
        amount=Decimal("-300.00"), description_raw="Coffee A",
    ))
    await db_session.commit()
    await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=None,
        amount=Decimal("-300.00"), description_raw="Coffee B",
    ))
    await db_session.commit()
    assert await _count(db_session, holding.id) == 2


# ── user_category preservation ────────────────────────────────────────────────

async def test_user_category_survives_merge(db_session, account):
    person, holding = account
    sid, _ = await match_or_insert(db_session, _cand(
        holding, person, source="sms", txn_ref="999999999999", amount=Decimal("-1200.00"),
    ))
    # User manually categorizes the provisional SMS row
    txn = await db_session.get(Transaction, sid)
    txn.user_category = "Lending"
    await db_session.commit()

    # Statement confirms the same event
    cid, status = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref="999999999999",
        amount=Decimal("-1200.00"), description_raw="UPI/P2A/999999999999/Friend",
    ))
    await db_session.commit()
    assert status == "merged"
    merged = await db_session.get(Transaction, cid)
    assert merged.user_category == "Lending"     # sacred — preserved
    assert merged.confidence == "manual"          # user intent elevates confidence


# ── Tier-0 prefix-aware ref match (truncated alert-email ref) ──────────────────

async def test_statement_then_truncated_email_ref_merges(db_session, account):
    """Axis alert email carries a truncated ACH ref that is a prefix of the
    statement's full ref → must still merge (no duplicate Groww SIP)."""
    person, holding = account
    full = "0000JT4J5WAAS8AIYI260901320352"
    # Statement first, full reference
    sid, _ = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=full,
        amount=Decimal("-50000.00"),
        description_raw=f"ACH-DR-Groww-{full}-UTIB7",
    ))
    await db_session.commit()
    # Email later, truncated reference (prefix of the full one)
    eid, status = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref="0000JT4J5WAAS",
        amount=Decimal("-50000.00"),
        description_raw="Dear Rohan Verma, Thank you for buying",
    ))
    await db_session.commit()
    assert status == "duplicate"          # email yields to authoritative statement
    assert eid == sid
    assert await _count(db_session, holding.id) == 1


async def test_short_refs_do_not_prefix_collide(db_session, account):
    """Short numeric RRNs must match only exactly — never by prefix."""
    person, holding = account
    await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref="12345",
        amount=Decimal("-100.00"), description_raw="A",
    ))
    await db_session.commit()
    # Different event whose ref happens to share the prefix — must NOT merge.
    _, status = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_ref="123456789",
        amount=Decimal("-100.00"), description_raw="B",
    ))
    await db_session.commit()
    assert status == "inserted"
    assert await _count(db_session, holding.id) == 2


async def test_statement_whitespace_variant_is_deduped(db_session, account):
    """Same statement line re-parsed with different spacing ('GUP TA' vs 'GUPTA')
    must dedupe via the whitespace-insensitive Tier-0.5 content match."""
    person, holding = account
    await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=None,
        amount=Decimal("-215.00"), description_raw="UPI-MANOJ KUMAR YAD AV", balance=Decimal("1000"),
    ))
    await db_session.commit()
    _, status = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_ref=None,
        amount=Decimal("-215.00"), description_raw="UPI-MANOJ KUMAR YADAV", balance=Decimal("900"),
    ))
    await db_session.commit()
    assert status == "duplicate"
    assert await _count(db_session, holding.id) == 1


async def test_forex_sms_then_statement_merges_and_preserves_tag(db_session, account):
    """A pending 0-INR forex SMS/email alert merges with the later statement row,
    populates the realized INR amount, and preserves the [USD ...] badge."""
    person, holding = account
    sid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="sms", txn_date=date(2026, 12, 4),
        amount=Decimal("0.00"), merchant_clean="COMMANDCODE.AI",
        description_raw="[USD 1.36] USD 1.36 spent on YES BANK Card X6109 @COMMANDCODE.AI",
    ))
    await db_session.commit()
    assert s1 == "inserted"

    cid, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_date=date(2026, 12, 5),
        amount=Decimal("-118.50"),
        description_raw="COMMANDCODE.AI SAN FRANCISCO US - Ref No: MT26338",
    ))
    await db_session.commit()
    assert s2 == "merged"
    assert cid == sid
    assert await _count(db_session, holding.id) == 1

    txn = await db_session.get(Transaction, cid)
    assert txn.amount == Decimal("-118.50")
    assert txn.is_pending is False
    assert txn.description_raw.startswith("[USD 1.36] COMMANDCODE.AI")


async def test_forex_statement_then_email_attaches_tag(db_session, account):
    """If the statement arrived first, a later forex email attaches the [USD ...] tag."""
    person, holding = account
    cid, s1 = await match_or_insert(db_session, _cand(
        holding, person, source="statement", txn_date=date(2026, 10, 1),
        amount=Decimal("-945.00"),
        description_raw="SC* STACKSOCIAL LOS ANGELES US",
    ))
    await db_session.commit()
    assert s1 == "inserted"

    eid, s2 = await match_or_insert(db_session, _cand(
        holding, person, source="email", txn_date=date(2026, 10, 1),
        amount=Decimal("0.00"), merchant_clean="SC* STACKSOCIAL",
        description_raw="[USD 11.00] USD 11.00 has been spent...",
    ))
    await db_session.commit()
    assert s2 == "duplicate"
    assert eid == cid
    assert await _count(db_session, holding.id) == 1

    txn = await db_session.get(Transaction, cid)
    assert txn.amount == Decimal("-945.00")
    assert txn.description_raw.startswith("[USD 11.00] ")
