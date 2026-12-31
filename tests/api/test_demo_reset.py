"""
Regression guard for the public demo account (api/services/demo_reset.py),
seeded/reset nightly for the landing page's "live demo" login.

Covers: (1) reset is idempotent — re-running keeps the same person and row
counts instead of duplicating or orphaning data; (2) is_demo defaults false
for every other person, so the flag never accidentally marks a real account;
(3) the seeded data is actually varied — spans a year, hits several
categories, and includes pending/needs_review rows — not just non-empty.
"""

import uuid

import pytest
from sqlalchemy import func, select

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.recurring import RecurringSeries
from api.models.transactions import Transaction
from api.services.demo_reset import DEMO_EMAIL, reset_demo_account


async def _counts(session, person_id):
    holdings = (await session.execute(
        select(func.count()).select_from(Holding).where(Holding.person_id == person_id)
    )).scalar()
    txns = (await session.execute(
        select(func.count()).select_from(Transaction).where(Transaction.person_id == person_id)
    )).scalar()
    bills = (await session.execute(
        select(func.count()).select_from(Bill).where(Bill.person_id == person_id)
    )).scalar()
    recurring = (await session.execute(
        select(func.count()).select_from(RecurringSeries).where(RecurringSeries.person_id == person_id)
    )).scalar()
    return holdings, txns, bills, recurring


@pytest.mark.asyncio
async def test_reset_is_idempotent(db_session):
    person_id_1 = await reset_demo_account(db_session)
    counts_1 = await _counts(db_session, person_id_1)
    assert all(c > 0 for c in counts_1)

    person_id_2 = await reset_demo_account(db_session)
    counts_2 = await _counts(db_session, person_id_2)

    # Same person reused across resets, not a new one each time.
    assert person_id_2 == person_id_1
    # Row counts identical — a naive re-seed without wiping first would double them.
    assert counts_2 == counts_1

    person = await db_session.get(Person, person_id_1)
    assert person.email == DEMO_EMAIL
    assert person.is_demo is True


@pytest.mark.asyncio
async def test_reset_produces_varied_realistic_data(db_session):
    person_id = await reset_demo_account(db_session)

    txns = (await db_session.execute(
        select(Transaction).where(Transaction.person_id == person_id)
    )).scalars().all()

    months = {(t.txn_date.year, t.txn_date.month) for t in txns}
    assert len(months) >= 12, "expected a full year of transaction history"

    categories = {t.category for t in txns if t.category}
    assert len(categories) >= 8, "expected variety across standard categories"

    assert any(t.source == "sms" and not t.is_pending for t in txns), "expected confirmed SMS-sourced rows"
    assert any(t.needs_review for t in txns), "expected at least one needs_review row"

    holdings_count = (await db_session.execute(
        select(func.count()).select_from(Holding).where(Holding.person_id == person_id)
    )).scalar()
    assert holdings_count >= 15, "expected a realistic multi-account/multi-holding spread"

    statuses = {
        r[0] for r in (await db_session.execute(
            select(RecurringSeries.status).where(RecurringSeries.person_id == person_id)
        )).all()
    }
    assert "candidate" in statuses, "expected the recurring candidate-review queue to be non-empty"


@pytest.mark.asyncio
async def test_is_demo_defaults_false_for_a_normal_person(db_session):
    person = Person(id=uuid.uuid4(), name="Real User", email="real@example.com")
    db_session.add(person)
    await db_session.commit()
    await db_session.refresh(person)
    assert person.is_demo is False
