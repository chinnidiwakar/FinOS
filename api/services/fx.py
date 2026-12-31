"""INR reporting-currency conversion for mixed-currency holdings."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.tracking import ExchangeRate

logger = logging.getLogger(__name__)

REPORTING_CURRENCY = "INR"
TRACKED_QUOTES = ("USD", "EUR", "GBP", "AED", "SGD")
_YAHOO_PAIR = {
    "USD": "https://query1.finance.yahoo.com/v8/finance/chart/INR=X?interval=1d&range=1d",
    "EUR": "https://query1.finance.yahoo.com/v8/finance/chart/EURINR=X?interval=1d&range=1d",
    "GBP": "https://query1.finance.yahoo.com/v8/finance/chart/GBPINR=X?interval=1d&range=1d",
    "AED": "https://query1.finance.yahoo.com/v8/finance/chart/AEDINR=X?interval=1d&range=1d",
    "SGD": "https://query1.finance.yahoo.com/v8/finance/chart/SGDINR=X?interval=1d&range=1d",
}


def convert_to_inr(
    amount: Decimal,
    currency: str | None,
    rates: dict[tuple[str, str], Decimal],
) -> tuple[Decimal, bool]:
    """Return (inr_amount, fx_missing). Missing rates keep the native amount."""
    ccy = (currency or REPORTING_CURRENCY).upper()
    if ccy == REPORTING_CURRENCY:
        return amount, False
    rate = rates.get((ccy, REPORTING_CURRENCY))
    if rate is None:
        return amount, True
    return (amount * rate).quantize(Decimal("0.01")), False


async def latest_rates_to_inr(session: AsyncSession) -> dict[tuple[str, str], Decimal]:
    rows = (
        await session.execute(
            select(ExchangeRate)
            .where(ExchangeRate.quote == REPORTING_CURRENCY)
            .order_by(ExchangeRate.as_of_date.desc())
        )
    ).scalars().all()
    out: dict[tuple[str, str], Decimal] = {}
    for row in rows:
        key = (row.base.upper(), row.quote.upper())
        if key not in out:
            out[key] = Decimal(str(row.rate))
    return out


async def _fetch_yahoo_rate(base: str) -> Decimal | None:
    url = _YAHOO_PAIR.get(base)
    if not url:
        return None
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with httpx.AsyncClient(timeout=10, headers=headers) as client:
            resp = await client.get(url)
        resp.raise_for_status()
        price = resp.json()["chart"]["result"][0]["meta"]["regularMarketPrice"]
        return Decimal(str(price))
    except Exception:
        logger.warning("fx: failed to fetch %sINR", base, exc_info=True)
        return None


async def refresh_exchange_rates(session: AsyncSession, as_of: date | None = None) -> int:
    """Fetch tracked quotes into INR and upsert today's rows. Returns rows written."""
    day = as_of or date.today()
    written = 0
    for base in TRACKED_QUOTES:
        rate = await _fetch_yahoo_rate(base)
        if rate is None:
            continue
        stmt = (
            pg_insert(ExchangeRate)
            .values(
                id=uuid4(),
                base=base,
                quote=REPORTING_CURRENCY,
                as_of_date=day,
                rate=rate,
                source="yahoo",
            )
            .on_conflict_do_update(
                constraint="uq_exchange_rates_pair_date",
                set_={"rate": rate, "source": "yahoo"},
            )
        )
        await session.execute(stmt)
        written += 1
    if written:
        await session.commit()
    return written


async def run_fx_refresh_job() -> None:
    from api.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        await refresh_exchange_rates(session)
