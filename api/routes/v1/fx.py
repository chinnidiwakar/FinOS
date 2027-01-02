"""Multi-currency endpoints: FX rates, manual overrides, conversion, display currency."""

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from api.core.deps import DB, PersonID
from api.models.persons import Person
from api.schemas.fx import (
    FxConvertResult,
    FxPreferenceRead,
    FxPreferenceUpdate,
    FxRateRead,
    FxRateSetRequest,
    FxRefreshResult,
)
from api.services import fx

router = APIRouter()


def _to_read(row) -> FxRateRead:
    return FxRateRead(
        id=getattr(row, "id", None),
        base=row.base,
        quote=row.quote,
        rate=row.rate,
        as_of_date=row.as_of_date,
        source=row.source,
    )


@router.get("/rates", response_model=list[FxRateRead])
async def list_fx_rates(db: DB):
    rows = await fx.latest_rate_rows(db)
    return [_to_read(r) for r in rows]


@router.put("/rates/{currency}", response_model=FxRateRead)
async def put_fx_rate(currency: str, body: FxRateSetRequest, db: DB):
    try:
        row = await fx.set_manual_rate(
            db,
            currency,
            body.rate,
            quote=body.quote,
            as_of=body.as_of_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _to_read(row)


@router.post("/refresh", response_model=FxRefreshResult)
async def refresh_fx(db: DB):
    written = await fx.refresh_exchange_rates(db)
    return FxRefreshResult(written=written)


@router.get("/convert", response_model=FxConvertResult)
async def convert_fx(
    db: DB,
    amount: Decimal = Query(description="Amount in from_currency"),
    from_currency: str = Query(default="INR"),
    to_currency: str = Query(default="INR"),
):
    try:
        src = fx.normalize_currency(from_currency)
        dst = fx.normalize_currency(to_currency)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    rates = await fx.latest_rates(db)
    converted, rate, missing = fx.convert_currency(amount, src, dst, rates)
    return FxConvertResult(
        amount=amount,
        from_currency=src,
        to_currency=dst,
        converted_amount=converted,
        rate=rate,
        missing=missing,
    )


@router.get("/preferences", response_model=FxPreferenceRead)
async def get_fx_preferences(db: DB, person_id: PersonID):
    person = await db.get(Person, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return FxPreferenceRead(display_currency=person.display_currency or "INR")


@router.patch("/preferences", response_model=FxPreferenceRead)
async def update_fx_preferences(body: FxPreferenceUpdate, db: DB, person_id: PersonID):
    try:
        ccy = fx.normalize_currency(body.display_currency)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    person = await db.get(Person, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Person not found")
    person.display_currency = ccy
    await db.commit()
    await db.refresh(person)
    return FxPreferenceRead(display_currency=person.display_currency)
