"""
Regression coverage for rule_learning.py — mining user_category corrections
into personal category_rules (2026-07-11).

Each test exercises one guardrail found necessary while designing this:
repeated agreeing corrections become an active rule; a single correction or
disagreeing ones become a suggestion only; rails-shaped and bare-word
Transfer patterns are refused outright (the class of bug behind two past
incidents where a blanket rails pattern hid real spend); reruns are
idempotent; and a merchant already covered by an active rule with the same
category is skipped.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.services.rule_learning import learn_rules_from_corrections


def _corrected_txn(person, *, merchant_clean, description_raw, user_category, n=1):
    return [
        Transaction(
            id=uuid.uuid4(), account_id=person.holding_id, person_id=person.id,
            txn_date=date(2026, 4, i + 1), amount=Decimal("-100.00"),
            description_raw=description_raw, merchant_clean=merchant_clean,
            txn_type=TxnType.standard, source="statement",
            source_row_hash=str(uuid.uuid4()), user_category=user_category,
        )
        for i in range(n)
    ]


@pytest.fixture
def person(db_session):
    async def _make():
        p = Person(id=uuid.uuid4(), name="Test")
        db_session.add(p)
        holding = Holding(
            id=uuid.uuid4(), person_id=p.id, holding_type="savings_account",
            nickname="Test Savings", institution="Axis", currency="INR",
            is_asset=True, metadata_={"account_number": "123"},
        )
        db_session.add(holding)
        await db_session.commit()
        p.holding_id = holding.id  # stash for _corrected_txn's account_id
        return p
    return _make


@pytest.mark.asyncio
async def test_two_agreeing_corrections_create_an_active_rule(db_session, person):
    p = await person()
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Manoj Kumar Yadav",
        description_raw="UPI-MANOJ KUMAR YADAV", user_category="Groceries", n=2,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 1

    rows = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.person_id == p.id)
    )).scalars().all()
    assert len(rows) == 1
    rule = rows[0]
    assert rule.category == "Groceries"
    assert rule.source == "learned"
    assert rule.is_active is True


@pytest.mark.asyncio
async def test_single_correction_creates_a_suggestion_only(db_session, person):
    p = await person()
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Vaibhav Fil",
        description_raw="Merchant Name: VAIBHAV FIL", user_category="Shopping", n=1,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 1

    rule = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.person_id == p.id)
    )).scalar_one()
    assert rule.is_active is False  # suggestion, not auto-applied
    assert rule.source == "learned"


@pytest.mark.asyncio
async def test_disagreeing_corrections_create_a_suggestion_not_an_active_rule(db_session, person):
    p = await person()
    txns = _corrected_txn(
        p, merchant_clean="Gaurav", description_raw="UPI-GAURAV", user_category="Lending", n=1,
    ) + _corrected_txn(
        p, merchant_clean="Gaurav", description_raw="UPI-GAURAV", user_category="Other", n=1,
    )
    db_session.add_all(txns)
    await db_session.commit()

    await learn_rules_from_corrections(db_session, p.id)

    rule = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.person_id == p.id)
    )).scalar_one()
    assert rule.is_active is False


@pytest.mark.asyncio
async def test_rails_only_pattern_is_never_created(db_session, person):
    """A merchant key that's just a payment-rail token must never become a
    rule, active or suggested — this is the exact shape of the two past
    incidents where a blanket rails rule hid real spend."""
    p = await person()
    db_session.add_all(_corrected_txn(
        p, merchant_clean=None, description_raw="UPI/P2A/123456789012/",
        user_category="Transfer", n=2,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 0


@pytest.mark.asyncio
async def test_transfer_pattern_requires_a_recipient_name(db_session, person):
    """A single-word pattern must never be learned as a Transfer rule —
    Transfer rules must be anchored to a real recipient name (>=2 tokens)."""
    p = await person()
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Bankxxxx", description_raw="Bankxxxx account",
        user_category="Transfer", n=2,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 0


@pytest.mark.asyncio
async def test_rerun_is_idempotent(db_session, person):
    p = await person()
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Manoj Kumar Yadav",
        description_raw="UPI-MANOJ KUMAR YADAV", user_category="Groceries", n=2,
    ))
    await db_session.commit()

    await learn_rules_from_corrections(db_session, p.id)
    result2 = await learn_rules_from_corrections(db_session, p.id)

    assert result2["created"] == 0  # nothing new — already exists
    rows = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.person_id == p.id)
    )).scalars().all()
    assert len(rows) == 1  # not duplicated


@pytest.mark.asyncio
async def test_skips_merchant_already_covered_by_matching_active_rule(db_session, person):
    p = await person()
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="Manoj Kumar Yadav", pattern_type="contains",
        category="Groceries", priority=100, is_active=True, source="seed",
    ))
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Manoj Kumar Yadav",
        description_raw="UPI-MANOJ KUMAR YADAV", user_category="Groceries", n=2,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 0
    assert result["skipped_covered"] == 1


@pytest.mark.asyncio
async def test_still_learns_when_existing_rule_disagrees_with_correction(db_session, person):
    """The override case: an existing (e.g. global seed) rule matches this
    merchant with the WRONG category despite repeated corrections — a
    personal rule must still be created so it can outrank the global one."""
    p = await person()
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="Manoj Kumar Yadav", pattern_type="contains",
        category="Rent", priority=90, is_active=True, source="seed",
    ))
    db_session.add_all(_corrected_txn(
        p, merchant_clean="Manoj Kumar Yadav",
        description_raw="UPI-MANOJ KUMAR YADAV", user_category="Groceries", n=2,
    ))
    await db_session.commit()

    result = await learn_rules_from_corrections(db_session, p.id)
    assert result["created"] == 1

    rule = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.person_id == p.id)
    )).scalar_one()
    assert rule.category == "Groceries"
    assert rule.is_active is True
