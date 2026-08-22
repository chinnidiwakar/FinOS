"""
HDFC PPF statement sync: matches/creates a `ppf` holding by account number
and backfills holding_valuations from each parsed statement row — mirrors
sync/cams_sync.py's "holdings snapshot, not transactions" approach.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.repos.holdings import get_latest_valuations
from parsers.hdfc_ppf_pdf import ParsedPPFRow
from sync.ppf_statement_sync import sync_ppf_statement

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


def _row(d: date, deposit: str, balance: str) -> ParsedPPFRow:
    return ParsedPPFRow(
        txn_date=d, narration="NB Subscription", withdrawal=None,
        deposit=Decimal(deposit), closing_balance=Decimal(balance),
    )


async def test_creates_holding_when_no_match(db_session, person):
    rows = [_row(date(2026, 6, 6), "1000.00", "292645.00")]
    result = await sync_ppf_statement(db_session, person.id, "55000009991234", rows)

    assert result["created"] == 1
    assert result["rows_synced"] == 1
    assert result["closing_balance"] == 292645.00

    res = await db_session.execute(
        select(Holding).where(Holding.person_id == person.id, Holding.holding_type == "ppf")
    )
    holding = res.scalar_one()
    assert holding.metadata_["account_number"] == "55000009991234"


async def test_matches_existing_holding_by_account_number(db_session, person):
    existing = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="ppf",
        nickname="My PPF", institution="HDFC Bank", currency="INR", is_asset=True,
        metadata_={"account_number": "55000009991234"},
    )
    db_session.add(existing)
    await db_session.commit()

    rows = [_row(date(2026, 6, 6), "1000.00", "292645.00")]
    result = await sync_ppf_statement(db_session, person.id, "55000009991234", rows)

    assert result["created"] == 0
    assert result["updated"] == 1

    res = await db_session.execute(select(Holding).where(Holding.person_id == person.id))
    holdings = list(res.scalars())
    assert len(holdings) == 1
    assert holdings[0].id == existing.id
    assert holdings[0].nickname == "My PPF"  # unchanged — only valuations written


async def test_multiple_rows_backfill_valuation_history(db_session, person):
    rows = [
        _row(date(2026, 4, 6), "1000.00", "290645.00"),
        _row(date(2026, 5, 6), "1000.00", "291645.00"),
        _row(date(2026, 6, 6), "1000.00", "292645.00"),
    ]
    await sync_ppf_statement(db_session, person.id, "55000009991234", rows)

    res = await db_session.execute(
        select(Holding).where(Holding.person_id == person.id, Holding.holding_type == "ppf")
    )
    holding = res.scalar_one()

    vals = await db_session.execute(
        select(HoldingValuation).where(HoldingValuation.holding_id == holding.id)
    )
    rows_in_db = {v.as_of_date: v.value for v in vals.scalars()}
    assert len(rows_in_db) == 3
    assert rows_in_db[date(2026, 6, 6)] == Decimal("292645.0000")

    snapshots = await get_latest_valuations(db_session, [holding.id])
    assert snapshots[holding.id].value == Decimal("292645.0000")
    assert snapshots[holding.id].as_of_date == date(2026, 6, 6)


async def test_no_account_number_creates_holding_without_one(db_session, person):
    rows = [_row(date(2026, 6, 6), "1000.00", "292645.00")]
    result = await sync_ppf_statement(db_session, person.id, None, rows)

    assert result["created"] == 1
    res = await db_session.execute(
        select(Holding).where(Holding.person_id == person.id, Holding.holding_type == "ppf")
    )
    holding = res.scalar_one()
    assert "account_number" not in holding.metadata_


async def test_empty_rows_no_op(db_session, person):
    result = await sync_ppf_statement(db_session, person.id, "55000009991234", [])
    assert result == {
        "created": 0, "updated": 0, "rows_synced": 0,
        "as_of": None, "closing_balance": None,
    }
