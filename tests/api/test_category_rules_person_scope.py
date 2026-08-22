"""
Regression coverage for person-scoped category_rules (migration 0022,
2026-07-11) — the change that unblocks self-learning categorization.

Before this, category_rules had no owner: every rule was global, so a rule
learned from one person's corrections could never be added without silently
applying to everyone. person_id=NULL now means "global seed rule"; a set
person_id means a personal (user-added or learned) rule, which must:
  - be visible only to its owner (plus the global catalog),
  - outrank a global rule at equal priority,
  - be editable/deletable only by its owner.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.repos.category_rules import get_active_rules_ordered, list_rules
from api.services.categorization import apply_rules_to_txn


async def _make_person_with_holding(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    holding = Holding(
        id=uuid.uuid4(), person_id=p.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)
    await db_session.commit()
    return p, holding


@pytest.mark.asyncio
async def test_personal_rule_outranks_global_rule_at_equal_priority(db_session):
    p1, holding1 = await _make_person_with_holding(db_session)
    p2, _ = await _make_person_with_holding(db_session)

    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="gupta", pattern_type="contains",
        category="Rent", priority=100, is_active=True, source="seed",  # global
    ))
    db_session.add(CategoryRule(
        id=uuid.uuid4(), person_id=p1.id, pattern="gupta", pattern_type="contains",
        category="Groceries", priority=100, is_active=True, source="learned",
    ))
    await db_session.commit()

    txn = Transaction(
        id=uuid.uuid4(), account_id=holding1.id, person_id=p1.id,
        txn_date=date(2026, 4, 1), amount=Decimal("-100.00"),
        description_raw="UPI-GUPTA", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    db_session.add(txn)
    await db_session.commit()

    await apply_rules_to_txn(db_session, txn.id, p1.id)
    await db_session.refresh(txn)
    assert txn.category == "Groceries"  # personal rule won, not the global one

    # Person 2 has no personal rule for this pattern — only sees the global one
    rules_for_p2 = await get_active_rules_ordered(db_session, p2.id)
    assert all(r.category != "Groceries" for r in rules_for_p2 if r.person_id is not None)


@pytest.mark.asyncio
async def test_person_never_sees_another_persons_personal_rule(db_session):
    p1, _ = await _make_person_with_holding(db_session)
    p2, _ = await _make_person_with_holding(db_session)

    db_session.add(CategoryRule(
        id=uuid.uuid4(), person_id=p1.id, pattern="secret vendor", pattern_type="contains",
        category="Shopping", priority=100, is_active=True, source="user",
    ))
    await db_session.commit()

    rules_for_p2 = await list_rules(db_session, p2.id)
    assert all(r.pattern != "secret vendor" for r in rules_for_p2)

    active_for_p2 = await get_active_rules_ordered(db_session, p2.id)
    assert all(r.pattern != "secret vendor" for r in active_for_p2)


@pytest.mark.asyncio
async def test_global_seed_rule_still_visible_and_active_for_everyone(db_session):
    p1, holding1 = await _make_person_with_holding(db_session)

    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="swiggy", pattern_type="contains",
        category="Food & Dining", priority=100, is_active=True, source="seed",
    ))
    await db_session.commit()

    rules = await list_rules(db_session, p1.id)
    assert any(r.pattern == "swiggy" for r in rules)

    active_rules = await get_active_rules_ordered(db_session, p1.id)
    assert any(r.pattern == "swiggy" for r in active_rules)


@pytest.mark.asyncio
async def test_apply_rules_to_txn_bumps_hit_count(db_session):
    p, holding = await _make_person_with_holding(db_session)
    rule = CategoryRule(
        id=uuid.uuid4(), pattern="groww", pattern_type="contains",
        category="Investments", priority=100, is_active=True, source="seed",
    )
    db_session.add(rule)
    txn = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=p.id,
        txn_date=date(2026, 4, 1), amount=Decimal("-100.00"),
        description_raw="GROWW SIP", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    db_session.add(txn)
    await db_session.commit()

    await apply_rules_to_txn(db_session, txn.id, p.id)

    refreshed = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.id == rule.id)
    )).scalar_one()
    assert refreshed.hit_count == 1
    assert refreshed.last_matched_at is not None


@pytest.mark.asyncio
async def test_rule_that_never_matches_keeps_zero_hit_count(db_session):
    p, holding = await _make_person_with_holding(db_session)
    dead_rule = CategoryRule(
        id=uuid.uuid4(), pattern="this never matches anything", pattern_type="contains",
        category="Other", priority=100, is_active=True, source="seed",
    )
    db_session.add(dead_rule)
    txn = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=p.id,
        txn_date=date(2026, 4, 1), amount=Decimal("-100.00"),
        description_raw="unrelated merchant text", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    db_session.add(txn)
    await db_session.commit()

    await apply_rules_to_txn(db_session, txn.id, p.id)

    refreshed = (await db_session.execute(
        select(CategoryRule).where(CategoryRule.id == dead_rule.id)
    )).scalar_one()
    assert refreshed.hit_count == 0
    assert refreshed.last_matched_at is None
