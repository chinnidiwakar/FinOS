"""Multi-currency: FX rate overrides, cross conversion, display currency preference."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.models.persons import Person
from api.models.tracking import ExchangeRate
from api.routes.v1.fx import (
    convert_fx,
    get_fx_preferences,
    list_fx_rates,
    put_fx_rate,
    update_fx_preferences,
)
from api.schemas.fx import FxPreferenceUpdate, FxRateSetRequest
from api.services import fx

pytestmark = pytest.mark.asyncio


async def test_manual_rates_latest_and_conversion(db_session):
    await put_fx_rate(
        "usd", FxRateSetRequest(rate=Decimal("85.50")), db_session
    )
    # Older EUR rate, newer EUR rate overrides in latest listing
    await put_fx_rate(
        "eur", FxRateSetRequest(rate=Decimal("90.00"), as_of_date=date.today() - timedelta(days=2)),
        db_session,
    )
    await put_fx_rate(
        "eur", FxRateSetRequest(rate=Decimal("92.00")), db_session
    )
    # Re-setting USD same day upserts (no duplicate row)
    await put_fx_rate("USD", FxRateSetRequest(rate=Decimal("86.00")), db_session)

    rows = await list_fx_rates(db_session)
    latest = {(r.base, r.quote): r for r in rows}
    assert latest[("USD", "INR")].rate == Decimal("86.00")
    assert latest[("EUR", "INR")].rate == Decimal("92.00")
    stored_usd = [
        r for r in (await db_session.execute(
            ExchangeRate.__table__.select().where(ExchangeRate.base == "USD")
        )).all()
    ]
    assert len(stored_usd) == 1

    res = await convert_fx(
        db_session,
        amount=Decimal("100"),
        from_currency="usd",
        to_currency="inr",
    )
    assert res.converted_amount == Decimal("8600.00")
    assert res.rate == Decimal("86.00")
    assert res.missing is False

    back = await convert_fx(
        db_session, amount=Decimal("8600"), from_currency="INR", to_currency="USD"
    )
    assert back.converted_amount == Decimal("100.00")
    assert back.missing is False

    cross = await convert_fx(
        db_session, amount=Decimal("100"), from_currency="USD", to_currency="EUR"
    )
    assert cross.missing is False
    assert cross.converted_amount == pytest.approx(Decimal("93.48"), abs=Decimal("0.02"))

    missing = await convert_fx(
        db_session, amount=Decimal("50"), from_currency="GBP", to_currency="INR"
    )
    assert missing.missing is True
    assert missing.converted_amount == Decimal("50.00")
    assert missing.rate is None


async def test_invalid_currency_and_rate_rejected(db_session):
    with pytest.raises(HTTPException) as exc:
        await put_fx_rate("US", FxRateSetRequest(rate=Decimal("1")), db_session)
    assert exc.value.status_code == 422
    with pytest.raises(ValueError):
        await fx.set_manual_rate(db_session, "INR", Decimal("1"), quote="INR")
    with pytest.raises(ValueError):
        fx.normalize_currency("123")


async def test_display_currency_preference(db_session):
    person = Person(id=uuid.uuid4(), name="FX User")
    db_session.add(person)
    await db_session.commit()
    pref = await get_fx_preferences(db_session, person.id)
    assert pref.display_currency == "INR"
    updated = await update_fx_preferences(
        FxPreferenceUpdate(display_currency="usd"), db_session, person.id
    )
    assert updated.display_currency == "USD"
    await db_session.refresh(person)
    assert person.display_currency == "USD"
    with pytest.raises(HTTPException):
        await update_fx_preferences(
            FxPreferenceUpdate(display_currency="EU1"), db_session, person.id
        )
