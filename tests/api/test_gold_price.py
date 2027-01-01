"""
Gold auto-valuation: fetch a real India 24K gold rate (INR/gram, Groww feed)
and purity-adjust it, then write the result as a holding_valuations row with
source="gold_price_api". fetch_india_24k_price_per_gram is monkeypatched
everywhere — no live network calls in the test suite.
"""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.services.gold_price import (
    _price_per_gram_inr,
    _should_price,
    apply_auto_valuation,
    fetch_india_24k_price_per_gram,
    gold_price_per_gram_inr,
    metal_quantity_grams,
    run_gold_price_job,
)

pytestmark = pytest.mark.asyncio

_PRICE_24K = Decimal("9476.00")


@pytest_asyncio.fixture
async def person_with_gold(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Gold coins", currency="INR", is_asset=True,
        metadata_={"quantity_grams": 10, "purity": "22K"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


def test_price_per_gram_24k():
    assert _price_per_gram_inr(_PRICE_24K, "24K") == Decimal("9476.00")


def test_price_per_gram_22k_applies_purity_factor():
    # 9476 * 0.916 = 8680.016
    assert _price_per_gram_inr(_PRICE_24K, "22K") == Decimal("8680.016")


def test_price_per_gram_unset_purity_defaults_to_24k():
    assert _price_per_gram_inr(_PRICE_24K, None) == _price_per_gram_inr(_PRICE_24K, "24K")


def test_price_per_gram_unknown_purity_defaults_to_24k():
    assert _price_per_gram_inr(_PRICE_24K, "Other") == _price_per_gram_inr(_PRICE_24K, "24K")


async def test_gold_price_per_gram_inr_fetches_and_applies_purity(monkeypatch):
    async def fake_fetch(city=None):
        return _PRICE_24K

    monkeypatch.setattr("api.services.gold_price.fetch_india_24k_price_per_gram", fake_fetch)

    price = await gold_price_per_gram_inr("24K")
    assert price == Decimal("9476.00")


async def test_apply_auto_valuation_writes_purity_adjusted_value(db_session, person_with_gold):
    _, holding = person_with_gold

    value = await apply_auto_valuation(db_session, holding, _PRICE_24K)

    # 10 grams * 8680.016 (22K-adjusted price/gram) = 86800.16
    assert value == Decimal("86800.160")
    result = await db_session.execute(
        select(HoldingValuation).where(HoldingValuation.holding_id == holding.id)
    )
    row = result.scalar_one()
    assert row.value == Decimal("86800.1600")
    assert row.source == "gold_price_api"


async def test_apply_auto_valuation_uses_quantity_when_grams_missing(db_session, person_with_gold):
    person, _ = person_with_gold
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Legacy gold", currency="INR", is_asset=True,
        metadata_={"quantity": 2, "purity": "24K"},
    )
    db_session.add(holding)
    await db_session.commit()

    value = await apply_auto_valuation(db_session, holding, _PRICE_24K)
    assert value == Decimal("18952.00")
    assert holding.metadata_["quantity_grams"] == 2.0


async def test_apply_auto_valuation_raises_without_quantity_grams(db_session, person_with_gold):
    person, _ = person_with_gold
    bare = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Gold, no weight on file", currency="INR", is_asset=True,
        metadata_={},
    )
    db_session.add(bare)
    await db_session.commit()

    with pytest.raises(ValueError):
        await apply_auto_valuation(db_session, bare, _PRICE_24K)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


_FAKE_FEED = {"rates": [
    {"city": "Mumbai", "todayPrice": 14908, "yesterdayPrice": 14908},
    {"city": "Chennai", "todayPrice": 15120, "yesterdayPrice": 15120},
]}


async def test_fetch_india_24k_price_matches_city(monkeypatch):
    async def fake_get(self, url):
        return _FakeResponse(_FAKE_FEED)

    monkeypatch.setattr("httpx.AsyncClient.get", fake_get)
    price = await fetch_india_24k_price_per_gram("chennai")  # case-insensitive
    assert price == Decimal("15120")


async def test_fetch_india_24k_price_falls_back_to_first_entry(monkeypatch):
    async def fake_get(self, url):
        return _FakeResponse(_FAKE_FEED)

    monkeypatch.setattr("httpx.AsyncClient.get", fake_get)
    price = await fetch_india_24k_price_per_gram("Atlantis")
    assert price == Decimal("14908")


async def test_fetch_india_24k_price_uses_yahoo_when_groww_fails(monkeypatch):
    async def fake_get(self, url):
        if "groww.in" in str(url):
            raise RuntimeError("groww down")
        if "GC=F" in str(url):
            return _FakeResponse({"chart": {"result": [{"meta": {"regularMarketPrice": 2650}}]}})
        if "INR=X" in str(url):
            return _FakeResponse({"chart": {"result": [{"meta": {"regularMarketPrice": 84}}]}})
        raise AssertionError(url)

    monkeypatch.setattr("httpx.AsyncClient.get", fake_get)
    price = await fetch_india_24k_price_per_gram()
    expected = ((Decimal("2650") * Decimal("84") / Decimal("31.1034768")) * Decimal("1.09")).quantize(Decimal("0.01"))
    assert price == expected


# ── _should_price pure predicate + per-holding job isolation ──────────────────

def test_metal_quantity_grams_falls_back_to_quantity():
    assert metal_quantity_grams({"quantity_grams": 10}) == Decimal("10")
    assert metal_quantity_grams({"quantity": "7.5"}) == Decimal("7.5")
    assert metal_quantity_grams({"quantity_grams": 0, "quantity": 4}) == Decimal("4")
    assert metal_quantity_grams({}) == Decimal("0")


def test_should_price_matrix():
    assert _should_price({"quantity_grams": 10}, True) is True
    assert _should_price({"quantity_grams": 10}, False) is True  # gold works without silver
    assert _should_price({"quantity_grams": 10, "metal": "gold"}, False) is True
    assert _should_price({"quantity": 8, "metal": "gold"}, True) is True
    assert _should_price({"quantity_grams": 10, "metal": "silver"}, True) is True
    assert _should_price({"quantity_grams": 10, "metal": "silver"}, False) is False
    assert _should_price({"quantity_grams": 0}, True) is False
    assert _should_price({"quantity_grams": "not-a-number"}, True) is False
    assert _should_price({}, True) is False
    assert _should_price(None, True) is False


class _FakeSessionLocal:
    def __init__(self, factory):
        self._factory = factory

    def __call__(self):
        return self._factory()


async def test_run_gold_price_job_isolates_per_holding_failure(
    db_session, monkeypatch
):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from api.services import gold_price

    person = Person(id=uuid.uuid4(), name="Gold Owner")
    db_session.add(person)
    bad = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Bad gold", currency="INR", is_asset=True,
        metadata_={"quantity_grams": 5, "purity": "24K"},
    )
    good = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Good gold", currency="INR", is_asset=True,
        metadata_={"quantity_grams": 10, "purity": "22K"},
    )
    db_session.add_all([bad, good])
    await db_session.commit()

    async def fake_fetch(city=None):
        return _PRICE_24K

    real_apply = gold_price.apply_auto_valuation

    async def flaky_apply(session, holding, price_24k=None, silver_999=None):
        if holding.id == bad.id:
            raise RuntimeError("bad holding")
        return await real_apply(session, holding, price_24k=price_24k, silver_999=silver_999)

    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    monkeypatch.setattr("api.core.database.AsyncSessionLocal", _FakeSessionLocal(factory))
    monkeypatch.setattr(gold_price, "fetch_india_24k_price_per_gram", fake_fetch)
    monkeypatch.setattr(gold_price, "apply_auto_valuation", flaky_apply)

    await run_gold_price_job()

    good_rows = (
        await db_session.execute(
            select(HoldingValuation).where(HoldingValuation.holding_id == good.id)
        )
    ).scalars().all()
    bad_rows = (
        await db_session.execute(
            select(HoldingValuation).where(HoldingValuation.holding_id == bad.id)
        )
    ).scalars().all()
    assert len(good_rows) == 1
    assert good_rows[0].source == "gold_price_api"
    assert bad_rows == []


async def test_run_gold_price_job_prices_gold_when_silver_fetch_fails(
    db_session, monkeypatch
):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from api.services import gold_price

    person = Person(id=uuid.uuid4(), name="Gold Owner 2")
    db_session.add(person)
    gold = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Gold", currency="INR", is_asset=True,
        metadata_={"quantity_grams": 10, "purity": "24K"},
    )
    silver = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold",
        nickname="Silver", currency="INR", is_asset=True,
        metadata_={"quantity_grams": 10, "metal": "silver"},
    )
    db_session.add_all([gold, silver])
    await db_session.commit()

    async def fake_gold(city=None):
        return _PRICE_24K

    async def failing_silver(city=None):
        raise RuntimeError("silver feed down")

    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    monkeypatch.setattr("api.core.database.AsyncSessionLocal", _FakeSessionLocal(factory))
    monkeypatch.setattr(gold_price, "fetch_india_24k_price_per_gram", fake_gold)
    monkeypatch.setattr(gold_price, "fetch_india_silver_price_per_gram", failing_silver)

    await run_gold_price_job()

    gold_rows = (
        await db_session.execute(
            select(HoldingValuation).where(HoldingValuation.holding_id == gold.id)
        )
    ).scalars().all()
    silver_rows = (
        await db_session.execute(
            select(HoldingValuation).where(HoldingValuation.holding_id == silver.id)
        )
    ).scalars().all()
    assert len(gold_rows) == 1
    assert silver_rows == []
