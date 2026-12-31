"""Live prices for manually tracked mutual funds, stocks/ETFs, and crypto."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.holding_reconcile import holding_owned_by_provider

logger = logging.getLogger(__name__)

_MFAPI = "https://api.mfapi.in/mf/{code}"
_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d"
_PROVIDERS = ("groww", "zerodha", "indmoney", "mfcentral", "cams_cas")


def _meta(holding) -> dict:
    # SQLAlchemy maps the JSON column as metadata_; Holding.metadata is the
    # ORM MetaData object and must never be treated as the holding payload.
    raw = getattr(holding, "metadata_", None)
    if isinstance(raw, dict):
        return dict(raw)
    raw = getattr(holding, "metadata", None)
    return dict(raw) if isinstance(raw, dict) else {}


def _provider_owned(holding) -> bool:
    meta = _meta(holding)
    htype = getattr(holding, "holding_type", None)
    return any(holding_owned_by_provider(htype, meta, p) for p in _PROVIDERS)


def should_reprice_holding(holding) -> bool:
    htype = getattr(holding, "holding_type", "") or ""
    meta = _meta(holding)
    if _provider_owned(holding):
        return False
    if htype == "mutual_fund":
        units = meta.get("units") or meta.get("quantity")
        return bool(meta.get("scheme_code") and units)
    if htype in {"stock", "etf"}:
        symbol = meta.get("trading_symbol") or meta.get("symbol")
        qty = meta.get("quantity") or meta.get("units")
        return bool(symbol and qty)
    if htype == "crypto":
        qty = meta.get("quantity") or meta.get("units")
        return bool((meta.get("symbol") or meta.get("trading_symbol")) and qty)
    return False


async def _yahoo_price(symbol: str) -> Decimal | None:
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with httpx.AsyncClient(timeout=10, headers=headers) as client:
            resp = await client.get(_YAHOO.format(symbol=symbol))
        resp.raise_for_status()
        price = resp.json()["chart"]["result"][0]["meta"]["regularMarketPrice"]
        return Decimal(str(price))
    except Exception:
        logger.debug("manual price: yahoo failed for %s", symbol, exc_info=True)
        return None


async def fetch_mf_nav(scheme_code: str) -> Decimal | None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(_MFAPI.format(code=scheme_code.strip()))
        resp.raise_for_status()
        data = resp.json().get("data") or []
        if not data:
            return None
        return Decimal(str(data[0]["nav"]))
    except Exception:
        logger.debug("manual price: mfapi failed for %s", scheme_code, exc_info=True)
        return None


async def price_holding(session, holding: Holding) -> Decimal | None:
    if not should_reprice_holding(holding):
        return None
    meta = _meta(holding)
    htype = holding.holding_type
    value: Decimal | None = None
    if htype == "mutual_fund":
        nav = await fetch_mf_nav(str(meta.get("scheme_code")))
        units = Decimal(str(meta.get("units") or meta.get("quantity") or 0))
        if nav is not None and units > 0:
            value = (nav * units).quantize(Decimal("0.01"))
    elif htype in {"stock", "etf"}:
        symbol = str(meta.get("trading_symbol") or meta.get("symbol")).upper()
        yahoo_symbol = symbol if "." in symbol else f"{symbol}.NS"
        px = await _yahoo_price(yahoo_symbol)
        qty = Decimal(str(meta.get("quantity") or meta.get("units") or 0))
        if px is not None and qty > 0:
            value = (px * qty).quantize(Decimal("0.01"))
    elif htype == "crypto":
        symbol = str(meta.get("symbol") or meta.get("trading_symbol")).upper()
        px = await _yahoo_price(f"{symbol}-INR")
        qty = Decimal(str(meta.get("quantity") or meta.get("units") or 0))
        if px is not None and qty > 0:
            value = (px * qty).quantize(Decimal("0.01"))
    if value is None:
        return None
    await upsert_holding_valuation(session, holding.id, date.today(), value, source="manual_price")
    return value


async def run_manual_price_job() -> None:
    from api.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        ids = list((await db.execute(
            select(Holding.id).where(
                Holding.is_active,
                Holding.holding_type.in_(("mutual_fund", "stock", "etf", "crypto")),
            )
        )).scalars())
    priced = skipped = failed = 0
    for hid in ids:
        async with AsyncSessionLocal() as db:
            try:
                holding = await db.get(Holding, hid)
                if holding is None or not should_reprice_holding(holding):
                    skipped += 1
                    continue
                result = await price_holding(db, holding)
                if result is None:
                    skipped += 1
                else:
                    priced += 1
            except Exception:
                failed += 1
                logger.exception("manual price job failed for %s", hid)
    logger.info("manual price job: priced=%d skipped=%d failed=%d", priced, skipped, failed)
