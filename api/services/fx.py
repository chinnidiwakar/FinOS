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


def normalize_currency(currency: str) -> str:
    ccy = (currency or "").strip().upper()
    if len(ccy) != 3 or not ccy.isalpha():
        raise ValueError(f"currency must be a 3-letter ISO code (got {currency!r})")
    return ccy


async def latest_rate_rows(session: AsyncSession) -> list[ExchangeRate]:
    """Latest rate row per (base, quote), newest first per pair."""
    rows = (
        await session.execute(
            select(ExchangeRate).order_by(
                ExchangeRate.as_of_date.desc(), ExchangeRate.created_at.desc()
            )
        )
    ).scalars().all()
    seen: set[tuple[str, str]] = set()
    out: list[ExchangeRate] = []
    for row in rows:
        key = (row.base.upper(), row.quote.upper())
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    out.sort(key=lambda r: (r.base, r.quote))
    return out


async def latest_rates(session: AsyncSession) -> dict[tuple[str, str], Decimal]:
    rows = await latest_rate_rows(session)
    return {(r.base.upper(), r.quote.upper()): Decimal(str(r.rate)) for r in rows}


def convert_currency(
    amount: Decimal,
    from_currency: str | None,
    to_currency: str | None,
    rates: dict[tuple[str, str], Decimal],
) -> tuple[Decimal, Decimal | None, bool]:
    """Convert between any two currencies via INR cross rates.

    Returns (converted_amount, rate_used, missing_rate).
    """
    src = normalize_currency(from_currency or REPORTING_CURRENCY)
    dst = normalize_currency(to_currency or REPORTING_CURRENCY)
    value = Decimal(str(amount))
    if src == dst:
        return value.quantize(Decimal("0.01")), Decimal("1"), False
    src_rate = Decimal("1") if src == REPORTING_CURRENCY else rates.get((src, REPORTING_CURRENCY))
    dst_rate = Decimal("1") if dst == REPORTING_CURRENCY else rates.get((dst, REPORTING_CURRENCY))
    if src_rate is None or dst_rate is None or dst_rate == 0:
        return value.quantize(Decimal("0.01")), None, True
    rate = (src_rate / dst_rate).quantize(Decimal("0.00000001"))
    return (value * src_rate / dst_rate).quantize(Decimal("0.01")), rate, False


async def set_manual_rate(
    session: AsyncSession,
    base: str,
    rate: Decimal,
    *,
    quote: str = REPORTING_CURRENCY,
    as_of: date | None = None,
) -> ExchangeRate:
    base_ccy = normalize_currency(base)
    quote_ccy = normalize_currency(quote)
    if base_ccy == quote_ccy:
        raise ValueError("base and quote currency must differ")
    if rate is None or Decimal(str(rate)) <= 0:
        raise ValueError("rate must be positive")
    day = as_of or date.today()
    stmt = (
        pg_insert(ExchangeRate)
        .values(
            id=uuid4(),
            base=base_ccy,
            quote=quote_ccy,
            as_of_date=day,
            rate=Decimal(str(rate)),
            source="manual",
        )
        .on_conflict_do_update(
            constraint="uq_exchange_rates_pair_date",
            set_={"rate": Decimal(str(rate)), "source": "manual"},
        )
    )
    await session.execute(stmt)
    await session.commit()
    return (
        await session.execute(
            select(ExchangeRate).where(
                ExchangeRate.base == base_ccy,
                ExchangeRate.quote == quote_ccy,
                ExchangeRate.as_of_date == day,
            )
        )
    ).scalar_one()
