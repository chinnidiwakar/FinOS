"""
DashboardSummary.net_worth_as_of — the oldest valuation date among holdings
feeding net_worth, because a composite total is only as fresh as its stalest
included component.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.routes.v1.dashboard import get_summary

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_two_holdings(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    older = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Old Account", currency="INR", is_asset=True, metadata_={},
    )
    newer = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock",
        nickname="Fresh Stock", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add_all([older, newer])
    await db_session.flush()
    old_date = date.today() - timedelta(days=30)
    new_date = date.today()
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=older.id, as_of_date=old_date,
        value=Decimal("1000.00"), source="test",
    ))
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=newer.id, as_of_date=new_date,
        value=Decimal("2000.00"), source="test",
    ))
    await db_session.commit()
    return person, old_date, new_date


async def test_net_worth_as_of_uses_oldest_included_valuation(db_session, person_with_two_holdings):
    person, old_date, new_date = person_with_two_holdings

    summary = await get_summary(db=db_session, person_id=person.id)

    assert summary.net_worth_as_of == str(old_date)


async def test_net_worth_as_of_none_when_no_valuations(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="No Valuation Yet", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add(holding)
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    assert summary.net_worth_as_of is None
    assert summary.net_worth_synced_at is None


async def test_net_worth_synced_at_advances_on_same_day_resync(db_session):
    """Regression for the 2026-08-07 "Updated 18h ago right after syncing"
    bug: net_worth_as_of (as_of_date-derived) is unaffected by a same-day
    re-sync, but net_worth_synced_at (real timestamp) must move."""
    from api.repos.holdings import upsert_holding_valuation

    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Account", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add(holding)
    await db_session.flush()

    today = date.today()
    await upsert_holding_valuation(db_session, holding.id, today, Decimal("1000"), source="test")
    summary_1 = await get_summary(db=db_session, person_id=person.id)

    await upsert_holding_valuation(db_session, holding.id, today, Decimal("1100"), source="test")
    summary_2 = await get_summary(db=db_session, person_id=person.id)

    assert summary_2.net_worth_as_of == summary_1.net_worth_as_of == str(today)  # unchanged
    assert summary_2.net_worth_synced_at > summary_1.net_worth_synced_at         # moved
