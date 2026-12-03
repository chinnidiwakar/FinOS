"""
GET /v1/investments/portfolio merges ETF holdings into the Stocks bucket.

Groww (the actual broker these come from) shows stocks and ETFs together in
one list; splitting them here just made it confusing to cross-check totals
against Groww's own app.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.routes.v1.investments import get_portfolio

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_stock_and_etf(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    stock = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock",
        nickname="Reliance", currency="INR", is_asset=True,
        metadata_={"invested_value": 1000.0},
    )
    etf = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="etf",
        nickname="Nifty BeES", currency="INR", is_asset=True,
        metadata_={"invested_value": 500.0},
    )
    db_session.add_all([stock, etf])
    await db_session.flush()
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2026, 7, 10),
        value=Decimal("1200.0"), source="test",
    ))
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=etf.id, as_of_date=date(2026, 7, 10),
        value=Decimal("600.0"), source="test",
    ))
    await db_session.commit()
    return person, stock, etf


async def test_portfolio_separates_etf_and_stock_buckets(db_session, person_with_stock_and_etf):
    person, _, _ = person_with_stock_and_etf

    portfolio = await get_portfolio(db_session, person.id)

    assert [t.holding_type for t in portfolio.by_type] == ["etf", "stock"]
    etf_bucket, stock_bucket = portfolio.by_type
    assert etf_bucket.label == "ETFs"
    assert etf_bucket.count == 1
    assert etf_bucket.current == 600.0
    assert stock_bucket.label == "Stocks"
    assert stock_bucket.count == 1
    assert stock_bucket.current == 1200.0


async def test_portfolio_reports_etf_holding_row_as_etf_type(db_session, person_with_stock_and_etf):
    person, _, etf = person_with_stock_and_etf

    portfolio = await get_portfolio(db_session, person.id)

    etf_row = next(r for r in portfolio.holdings if r.id == etf.id)
    assert etf_row.holding_type == "etf"


@pytest_asyncio.fixture
async def person_with_staggered_valuations(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    stock = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock",
        nickname="Reliance", currency="INR", is_asset=True, metadata_={},
    )
    etf = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="etf",
        nickname="Nifty BeES", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add_all([stock, etf])
    await db_session.flush()
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2026, 7, 1),
        value=Decimal("1200.0"), source="test",
    ))
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=etf.id, as_of_date=date(2026, 7, 10),
        value=Decimal("600.0"), source="test",
    ))
    await db_session.commit()
    return person


async def test_portfolio_bucket_last_synced_per_type(db_session, person_with_staggered_valuations):
    person = person_with_staggered_valuations

    portfolio = await get_portfolio(db_session, person.id)

    by_type = {b.holding_type: b for b in portfolio.by_type}
    assert by_type["stock"].last_synced == "2026-07-01"
    assert by_type["etf"].last_synced == "2026-07-10"


@pytest_asyncio.fixture
async def person_with_stale_stock_and_fresh_nps(db_session):
    """NPS/PPF/US-stock sync on a much rarer, often one-off conversational
    cadence than stock/etf/mutual_fund. If a one-off NPS sync happens to be
    newer than the stock/etf/mutual_fund data, the header's last_synced must
    not be pulled forward by it — that would falsely claim the equity data
    shown on the page is as fresh as today when it's actually a week old."""
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    stock = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock",
        nickname="Reliance", currency="INR", is_asset=True, metadata_={},
    )
    nps = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="nps",
        nickname="NPS Tier 1", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add_all([stock, nps])
    await db_session.flush()
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2026, 7, 25),
        value=Decimal("1200.0"), source="test",
    ))
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=nps.id, as_of_date=date(2026, 8, 1),
        value=Decimal("50000.0"), source="test",
    ))
    await db_session.commit()
    return person


async def test_portfolio_header_last_synced_excludes_slow_sync_types(
    db_session, person_with_stale_stock_and_fresh_nps,
):
    person = person_with_stale_stock_and_fresh_nps

    portfolio = await get_portfolio(db_session, person.id)

    # Must reflect the stock's own (older) sync date, not get pulled forward
    # by NPS's newer one-off sync...
    assert portfolio.last_synced == "2026-07-25"

    nps_bucket = next(t for t in portfolio.by_type if t.holding_type == "nps")
    # ...while NPS's own bucket still correctly reports its real, fresher date.
    assert nps_bucket.last_synced == "2026-08-01"


async def test_portfolio_last_synced_at_advances_on_same_day_resync(db_session):
    """Regression for the 2026-08-07 "Updated 18h ago right after syncing"
    bug: last_synced (as_of_date-derived) is unaffected by a same-day
    re-sync, but the new last_synced_at (real timestamp) must move — that's
    the whole point of adding it."""
    from api.repos.holdings import upsert_holding_valuation

    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    stock = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock",
        nickname="Reliance", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add(stock)
    await db_session.flush()

    today = date.today()
    await upsert_holding_valuation(db_session, stock.id, today, Decimal("1000"), source="test")
    portfolio_1 = await get_portfolio(db_session, person.id)
    bucket_1 = portfolio_1.by_type[0]

    await upsert_holding_valuation(db_session, stock.id, today, Decimal("1100"), source="test")
    portfolio_2 = await get_portfolio(db_session, person.id)
    bucket_2 = portfolio_2.by_type[0]

    assert bucket_2.last_synced == bucket_1.last_synced == str(today)  # unchanged
    assert bucket_2.last_synced_at > bucket_1.last_synced_at            # moved
    assert portfolio_2.last_synced_at > portfolio_1.last_synced_at      # header too
