"""
Gold valuation: fetch a real India-market 24K gold rate (INR/gram, by city)
from Groww's public web-asset feed, purity-adjust, then push it onto gold
holdings as a valuation — either on demand
(POST /v1/holdings/{id}/valuations/auto) or via the daily Cron job below.
Both write through upsert_holding_valuation with source="gold_price_api" so
they're distinguishable from a real manual entry.

Previously this combined two international spot/forex APIs (gold-api.com +
open.er-api.com) and approximated India's import duty + GST on top — that
understated a real digital-gold platform's (Gullak) displayed 24K rate by
~18.75%, and even the corrected duty+GST approximation still carried a small
unmodeled-margin residual. Switched 2026-06-19 to this Groww feed instead: a
real published India retail rate (no synthetic tax modeling needed), and it
lands within ~0.2% of the Gullak comparison that exposed the original bug.

Caveat: this is an undocumented internal web asset (no official API contract,
no versioning) — more fragile than a real API product. If it 404s or changes
shape, that's the first thing to check.
"""

import logging
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation

logger = logging.getLogger(__name__)

_GROWW_GOLD_RATES_URL = "https://resources.groww.in/web-assets/json/growth/gold-rates.json"
# Mumbai: India's bullion trade hub, the conventional reference city for
# "the" national gold rate (most cities cluster within ~1.7% of it anyway).
_DEFAULT_CITY = "Mumbai"

# Jewellery is rarely pure 24K; scale the 24K rate down accordingly.
# Unset/"Other" purity is treated as 24K. This still won't exactly match a
# jeweller's buy-back quote — making charges and dealer margin aren't modeled.
PURITY_FACTORS = {
    "24K": Decimal("1.0"),
    "22K": Decimal("0.916"),
    "18K": Decimal("0.75"),
}


async def fetch_india_24k_price_per_gram(city: str = _DEFAULT_CITY) -> Decimal:
    """Today's 24K gold rate (INR/gram) for `city`, falling back to the feed's first entry if not found."""
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(_GROWW_GOLD_RATES_URL)
    resp.raise_for_status()
    rates = resp.json()["rates"]
    for row in rates:
        if row["city"].strip().lower() == city.strip().lower():
            return Decimal(str(row["todayPrice"]))
    logger.warning("gold price: city %r not in Groww feed, falling back to %r", city, rates[0]["city"])
    return Decimal(str(rates[0]["todayPrice"]))


def _price_per_gram_inr(price_24k: Decimal, purity: str | None) -> Decimal:
    purity_factor = PURITY_FACTORS.get(purity or "", Decimal("1.0"))
    return price_24k * purity_factor


async def gold_price_per_gram_inr(purity: str | None) -> Decimal:
    """Fetch the upstream rate fresh and apply purity — used for a single on-demand request."""
    price_24k = await fetch_india_24k_price_per_gram()
    return _price_per_gram_inr(price_24k, purity)


async def apply_auto_valuation(
    session: AsyncSession, holding: Holding, price_24k: Decimal,
) -> Decimal:
    """Price one gold holding from an already-fetched 24K rate and write a valuation."""
    quantity_grams = Decimal(str(holding.metadata_.get("quantity_grams") or 0))
    if quantity_grams <= 0:
        raise ValueError("Holding has no quantity_grams set — nothing to price")
    price_per_gram = _price_per_gram_inr(price_24k, holding.metadata_.get("purity"))
    value = quantity_grams * price_per_gram
    await upsert_holding_valuation(session, holding.id, date.today(), value, source="gold_price_api")
    return value


# ── Daily job ─────────────────────────────────────────────────────────────────────

async def run_gold_price_job() -> None:
    """
    APScheduler entry point — auto-price every gold holding with quantity_grams
    set, across all persons. Fetches the rate ONCE for the whole run (not once
    per holding) and reuses it.
    """
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons

    try:
        price_24k = await fetch_india_24k_price_per_gram()
    except Exception:
        logger.exception("gold price job: failed to fetch upstream rate — skipping run")
        return

    async with AsyncSessionLocal() as db:
        persons = await list_persons(db)
        priced = 0
        for person in persons:
            result = await db.execute(
                select(Holding).where(
                    Holding.person_id == person.id,
                    Holding.holding_type == "gold",
                    Holding.is_active,
                )
            )
            for holding in result.scalars():
                if not holding.metadata_.get("quantity_grams"):
                    continue
                try:
                    await apply_auto_valuation(db, holding, price_24k)
                    priced += 1
                except Exception:
                    logger.exception("gold price job: failed for holding %s", holding.id)
        if priced:
            logger.info("gold price job: priced %d holding(s)", priced)
