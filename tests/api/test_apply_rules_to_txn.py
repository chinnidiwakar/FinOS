"""
Regression coverage for apply_rules_to_txn — the single-row categorization
path introduced during the 2026-07-08 deep audit.

Before this, every SMS/email insert called apply_rules(), which re-matches
the rule list against the person's ENTIRE transaction history — an
O(transactions x rules) sweep triggered by every single new message, with no
upper bound as history grows. apply_rules_to_txn scopes the same matching
core to exactly one row.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.services.categorization import apply_rules_to_txn


@pytest.fixture
def account_and_rule(db_session):
    async def _make():
        person = Person(id=uuid.uuid4(), name="Test")
        db_session.add(person)
        holding = Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
            nickname="Test Savings", institution="Axis", currency="INR",
            is_asset=True, metadata_={"account_number": "123"},
        )
        db_session.add(holding)
        db_session.add(CategoryRule(
            id=uuid.uuid4(), pattern="groww", pattern_type="contains",
            category="Investments", priority=10, is_active=True,
        ))
        await db_session.commit()
        return person, holding
    return _make


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="sms", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


@pytest.mark.asyncio
async def test_applies_matching_rule_to_the_named_txn(db_session, account_and_rule):
    person, holding = await account_and_rule()
    txn = _txn(person, holding, description_raw="GROWW SIP")
    db_session.add(txn)
    await db_session.commit()

    changed = await apply_rules_to_txn(db_session, txn.id, person.id)
    assert changed is True

    await db_session.refresh(txn)
    assert txn.category == "Investments"
    assert txn.txn_type == TxnType.investment


@pytest.mark.asyncio
async def test_does_not_touch_other_transactions(db_session, account_and_rule):
    """The whole point of the fix: only the named row is examined/written."""
    person, holding = await account_and_rule()
    target = _txn(person, holding, description_raw="GROWW SIP")
    other = _txn(person, holding, description_raw="GROWW SIP TOO")  # would also match the rule
    db_session.add_all([target, other])
    await db_session.commit()

    await apply_rules_to_txn(db_session, target.id, person.id)

    await db_session.refresh(target)
    await db_session.refresh(other)
    assert target.category == "Investments"
    assert other.category is None  # untouched — apply_rules() would have caught this one too


@pytest.mark.asyncio
async def test_refuses_to_touch_a_different_persons_transaction(db_session, account_and_rule):
    person, holding = await account_and_rule()
    other_person = Person(id=uuid.uuid4(), name="Other")
    db_session.add(other_person)
    txn = _txn(person, holding, description_raw="GROWW SIP")
    db_session.add(txn)
    await db_session.commit()

    changed = await apply_rules_to_txn(db_session, txn.id, other_person.id)
    assert changed is False

    await db_session.refresh(txn)
    assert txn.category is None


@pytest.mark.asyncio
async def test_no_matching_rule_returns_false(db_session, account_and_rule):
    person, holding = await account_and_rule()
    txn = _txn(person, holding, description_raw="totally unrelated merchant")
    db_session.add(txn)
    await db_session.commit()

    changed = await apply_rules_to_txn(db_session, txn.id, person.id)
    assert changed is False
