"""
Manual holding lifecycle: NPS/PPF/gold are entered or synced with no statement
ingest source, so balances come from add_manual_valuation and the holding
itself can be deleted outright (delete_holding) unless it has real transaction
history, in which case it must be deactivated instead.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.holdings import add_manual_valuation, delete_holding, get_latest_valuations

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_ppf(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="ppf",
        nickname="PPF", institution="SBI", currency="INR", is_asset=True,
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_add_manual_valuation_creates_balance(db_session, person_with_ppf):
    _, holding = person_with_ppf
    await add_manual_valuation(db_session, holding.id, Decimal("250000.00"))

    snapshots = await get_latest_valuations(db_session, [holding.id])
    assert snapshots[holding.id].value == Decimal("250000.0000")


async def test_add_manual_valuation_upserts_same_day(db_session, person_with_ppf):
    _, holding = person_with_ppf
    today = date.today()
    await add_manual_valuation(db_session, holding.id, Decimal("100"), today)
    await add_manual_valuation(db_session, holding.id, Decimal("200"), today)

    result = await db_session.execute(
        select(HoldingValuation).where(HoldingValuation.holding_id == holding.id)
    )
    rows = list(result.scalars())
    assert len(rows) == 1
    assert rows[0].value == Decimal("200.0000")
    assert rows[0].source == "manual"


async def test_upsert_same_day_advances_synced_at(db_session, person_with_ppf):
    """Regression for the 2026-08-07 "Updated 18h ago right after syncing"
    bug: as_of_date staying the same (same trading day) must not freeze
    synced_at — a same-day re-sync is exactly the case that needs synced_at
    to move so the freshness label reflects it."""
    _, holding = person_with_ppf
    today = date.today()
    await add_manual_valuation(db_session, holding.id, Decimal("100"), today)

    snap_1 = (await get_latest_valuations(db_session, [holding.id]))[holding.id]

    await add_manual_valuation(db_session, holding.id, Decimal("200"), today)

    snap_2 = (await get_latest_valuations(db_session, [holding.id]))[holding.id]

    assert snap_2.as_of_date == snap_1.as_of_date  # same trading day
    assert snap_2.synced_at > snap_1.synced_at      # but synced_at moved


async def test_delete_holding_removes_valuations(db_session, person_with_ppf):
    _, holding = person_with_ppf
    await add_manual_valuation(db_session, holding.id, Decimal("5000"))

    await delete_holding(db_session, holding)

    result = await db_session.execute(select(Holding).where(Holding.id == holding.id))
    assert result.scalar_one_or_none() is None
    result = await db_session.execute(
        select(HoldingValuation).where(HoldingValuation.holding_id == holding.id)
    )
    assert list(result.scalars()) == []


async def test_delete_holding_blocked_by_linked_transactions(db_session, person_with_ppf):
    person, holding = person_with_ppf
    db_session.add(Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date.today() - timedelta(days=1), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    ))
    await db_session.commit()

    with pytest.raises(ValueError):
        await delete_holding(db_session, holding)
