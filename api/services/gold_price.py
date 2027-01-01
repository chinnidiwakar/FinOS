"""
Gold & Silver valuation: fetch India-market 24K gold rate (INR/gram, by city)
from Groww's public web-asset feed (no auth required) and 999 silver rate,
with Redis 24h fallback caching, purity-adjust, and push onto gold/silver
holdings as a valuation — either on demand (POST /v1/holdings/{id}/valuations/auto)
or via the daily Cron job below. Both write through upsert_holding_valuation
with source="gold_price_api" so they're distinguishable from a manual entry.
"""

import logging
from datetime import date
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation

logger = logging.getLogger(__name__)

_GROWW_GOLD_RATES_URL = "https://resources.groww.in/web-assets/json/growth/gold-rates.json"
_GROWW_SILVER_RATES_URL = "https://resources.groww.in/web-assets/json/growth/silver-rates.json"
_YAHOO_GOLD_URL = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=1d&range=1d"
_YAHOO_SILVER_URL = "https://query1.finance.yahoo.com/v8/finance/chart/SI=F?interval=1d&range=1d"
_YAHOO_USDINR_URL = "https://query1.finance.yahoo.com/v8/finance/chart/INR=X?interval=1d&range=1d"
_TROY_OZ_TO_GRAMS = Decimal("31.1034768")
# India retail bullion landed factor over international spot (customs + GST)
_INDIA_BULLION_FACTOR = Decimal("1.09")
_DEFAULT_CITY = "Mumbai"
_CACHE_TTL_SECONDS = 86400
_HTTP_HEADERS = {"User-Agent": "Mozilla/5.0"}

PURITY_FACTORS = {
    "24K": Decimal("1.0"),
    "22K": Decimal("0.916"),
    "18K": Decimal("0.75"),
    "999": Decimal("1.0"),
}


async def _cache_rate(key: str, val: Decimal) -> None:
    try:
        from api.core.redis import get_redis
        redis = await get_redis()
        await redis.setex(key, _CACHE_TTL_SECONDS, str(val))
    except Exception:
        pass


async def _get_cached_rate(key: str) -> Decimal | None:
    try:
        from api.core.redis import get_redis
        redis = await get_redis()
        raw = await redis.get(key)
        if raw:
            return Decimal(raw.decode() if isinstance(raw, bytes) else raw)
    except Exception:
        pass
    return None


async def _yahoo_spot_inr_per_gram(spot_url: str) -> Decimal:
    async with httpx.AsyncClient(timeout=10, headers=_HTTP_HEADERS) as client:
        spot_resp, fx_resp = await client.get(spot_url), await client.get(_YAHOO_USDINR_URL)
    spot_resp.raise_for_status()
    fx_resp.raise_for_status()
    spot_usd = Decimal(str(spot_resp.json()["chart"]["result"][0]["meta"]["regularMarketPrice"]))
    usd_inr = Decimal(str(fx_resp.json()["chart"]["result"][0]["meta"]["regularMarketPrice"]))
    return ((spot_usd * usd_inr / _TROY_OZ_TO_GRAMS) * _INDIA_BULLION_FACTOR).quantize(Decimal("0.01"))


def metal_quantity_grams(meta: dict | None) -> Decimal:
    """Weight in grams from quantity_grams, falling back to quantity."""
    meta = meta or {}
    for key in ("quantity_grams", "quantity"):
        raw = meta.get(key)
        if raw is None or raw == "":
            continue
        try:
            qty = Decimal(str(raw))
        except (InvalidOperation, ValueError, TypeError):
            continue
        if qty > 0:
            return qty
    return Decimal("0")


async def fetch_india_24k_price_per_gram(city: str = _DEFAULT_CITY) -> Decimal:
    """Today's 24K gold rate (INR/gram) for `city`, with Yahoo and Redis fallbacks."""
    cache_key = f"finos:metal_rate:gold_24k:{city.strip().lower()}"
    try:
        async with httpx.AsyncClient(timeout=10, headers=_HTTP_HEADERS) as client:
            resp = await client.get(_GROWW_GOLD_RATES_URL)
        resp.raise_for_status()
        rates = resp.json()["rates"]
        price: Decimal | None = None
        for row in rates:
            if row["city"].strip().lower() == city.strip().lower():
                price = Decimal(str(row["todayPrice"]))
                break
        if price is None:
            logger.warning("gold price: city %r not in Groww feed, falling back to %r", city, rates[0]["city"])
            price = Decimal(str(rates[0]["todayPrice"]))
        await _cache_rate(cache_key, price)
        return price
    except Exception:
        logger.debug("gold price: Groww feed failed, trying Yahoo spot fallback", exc_info=True)

    try:
        price = await _yahoo_spot_inr_per_gram(_YAHOO_GOLD_URL)
        await _cache_rate(cache_key, price)
        return price
    except Exception:
        cached = await _get_cached_rate(cache_key)
        if cached is not None:
            logger.warning("gold price: upstream failed, using cached 24K rate %s", cached)
            return cached
        raise


async def fetch_india_silver_price_per_gram(city: str = _DEFAULT_CITY) -> Decimal:
    """Today's 999 Silver rate (INR/gram) from Groww, with Yahoo + Redis cache fallback."""
    cache_key = f"finos:metal_rate:silver_999:{city.strip().lower()}"
    try:
        async with httpx.AsyncClient(timeout=10, headers=_HTTP_HEADERS) as client:
            resp = await client.get(_GROWW_SILVER_RATES_URL)
        resp.raise_for_status()
        rates = resp.json()["rates"]
        price: Decimal | None = None
        for row in rates:
            if row["city"].strip().lower() == city.strip().lower():
                price = Decimal(str(row["todayPrice"]))
                break
        if price is None:
            price = Decimal(str(rates[0]["todayPrice"]))
        price = price.quantize(Decimal("0.01"))
        await _cache_rate(cache_key, price)
        return price
    except Exception:
        logger.debug("silver price: Groww feed failed, trying Yahoo spot fallback", exc_info=True)

    try:
        price = await _yahoo_spot_inr_per_gram(_YAHOO_SILVER_URL)
        await _cache_rate(cache_key, price)
        return price
    except Exception:
        cached = await _get_cached_rate(cache_key)
        if cached is not None:
            logger.warning("silver price: upstream failed, using cached rate %s", cached)
            return cached
        raise


async def get_live_metal_rates() -> dict:
    """Return live INR/gram rates for Gold (24K/22K/18K) and Silver (999)."""
    gold_24k = await fetch_india_24k_price_per_gram()
    silver_999: Decimal | None = None
    try:
        silver_999 = await fetch_india_silver_price_per_gram()
    except Exception:
        logger.debug("silver rate unavailable", exc_info=True)
    return {
        "gold_24k": float(gold_24k.quantize(Decimal("0.01"))),
        "gold_22k": float((gold_24k * PURITY_FACTORS["22K"]).quantize(Decimal("0.01"))),
        "gold_18k": float((gold_24k * PURITY_FACTORS["18K"]).quantize(Decimal("0.01"))),
        "silver_999": float(silver_999) if silver_999 is not None else None,
        "currency": "INR",
        "unit": "gram",
    }


def _price_per_gram_inr(price_24k: Decimal, purity: str | None) -> Decimal:
    purity_factor = PURITY_FACTORS.get(purity or "", Decimal("1.0"))
    return price_24k * purity_factor


async def gold_price_per_gram_inr(purity: str | None) -> Decimal:
    """Fetch the upstream rate fresh and apply purity — used for a single on-demand request."""
    price_24k = await fetch_india_24k_price_per_gram()
    return _price_per_gram_inr(price_24k, purity)


async def apply_auto_valuation(
    session: AsyncSession,
    holding: Holding,
    price_24k: Decimal | None = None,
    silver_999: Decimal | None = None,
) -> Decimal:
    """Price one gold/silver holding from live rate and write a valuation."""
    meta = dict(holding.metadata_ or {})
    quantity_grams = metal_quantity_grams(meta)
    if quantity_grams <= 0:
        raise ValueError("Holding has no quantity_grams set — nothing to price")
    meta["quantity_grams"] = float(quantity_grams)
    metal = str(meta.get("metal") or "gold").lower()
    if metal == "silver":
        base_rate = silver_999 if silver_999 is not None else await fetch_india_silver_price_per_gram()
        price_per_gram = base_rate
    else:
        base_rate = price_24k if price_24k is not None else await fetch_india_24k_price_per_gram()
        price_per_gram = _price_per_gram_inr(base_rate, meta.get("purity"))

    value = (quantity_grams * price_per_gram).quantize(Decimal("0.01"))
    meta["quantity"] = float(quantity_grams)
    meta["unit_price"] = float(price_per_gram.quantize(Decimal("0.01")))
    holding.metadata_ = meta
    await upsert_holding_valuation(session, holding.id, date.today(), value, source="gold_price_api")
    return value


# ── Daily job ─────────────────────────────────────────────────────────────────────

def _should_price(meta: dict | None, silver_available: bool) -> bool:
    """Pure predicate: does this holding have a priceable weight/rate?"""
    meta = meta or {}
    if metal_quantity_grams(meta) <= 0:
        return False
    metal = str(meta.get("metal") or "gold").lower()
    if metal == "silver" and not silver_available:
        return False
    return True


async def run_gold_price_job() -> None:
    """
    APScheduler entry point — auto-price every gold/silver holding with
    quantity_grams set, across all persons. Fetches rates ONCE per run.

    Each holding is priced in its own fresh AsyncSessionLocal session with
    per-holding catch/log/rollback, so one bad row can never poison or roll
    back the rest of the run.
    """
    from api.core.database import AsyncSessionLocal

    try:
        price_24k = await fetch_india_24k_price_per_gram()
    except Exception:
        logger.exception("gold price job: failed to fetch upstream gold rate — skipping run")
        return

    try:
        silver_999 = await fetch_india_silver_price_per_gram()
    except Exception:
        silver_999 = None
    silver_available = silver_999 is not None

    # Short read session: collect only holding IDs. Never hold this session
    # open while pricing/writing (each holding gets its own session below).
    try:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Holding.id).where(
                    Holding.holding_type == "gold",
                    Holding.is_active,
                )
            )
            holding_ids = list(result.scalars().all())
    except Exception:
        logger.exception("gold price job: failed to list holdings — skipping run")
        return

    priced = skipped = failed = 0
    for holding_id in holding_ids:
        async with AsyncSessionLocal() as db:
            try:
                holding = await db.get(Holding, holding_id)
                if holding is None or not holding.is_active or holding.holding_type != "gold":
                    skipped += 1
                    continue
                if not _should_price(holding.metadata_ or {}, silver_available):
                    skipped += 1
                    continue
                await apply_auto_valuation(
                    db, holding, price_24k=price_24k, silver_999=silver_999
                )
                await db.commit()
                priced += 1
            except Exception:
                failed += 1
                logger.exception("gold price job: failed for holding %s", holding_id)
                try:
                    await db.rollback()
                except Exception:
                    pass
    logger.info(
        "gold price job: priced %d gold/silver holding(s), skipped=%d failed=%d",
        priced, skipped, failed,
    )
