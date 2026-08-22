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
    apply_auto_valuation,
    fetch_india_24k_price_per_gram,
    gold_price_per_gram_inr,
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
