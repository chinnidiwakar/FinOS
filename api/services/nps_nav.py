"""
NPS NAV client & daily valuation job backed by https://npsnav.in/api.

- GET https://npsnav.in/api/schemes         -> full list of [scheme_code, scheme_name]
- GET https://npsnav.in/api/detailed/{code} -> live NAV, date, PFM, trailing returns
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation

logger = logging.getLogger(__name__)

_SCHEMES_URL = "https://npsnav.in/api/schemes"
_DETAILED_URL = "https://npsnav.in/api/detailed/{code}"
_SCHEMES_CACHE_KEY = "finos:nps:schemes"
_SCHEMES_TTL_SECONDS = 86400
_NAV_TTL_SECONDS = 43200

_MEMORY_SCHEMES: list[dict[str, str]] | None = None


def normalize_scheme_name(name: str) -> str:
    return " ".join(name.upper().split())


async def fetch_nps_schemes() -> list[dict[str, str]]:
    """Fetch all NPS scheme codes & names from npsnav.in, cached in Redis/memory."""
    global _MEMORY_SCHEMES
    try:
        from api.core.redis import get_redis
        redis = await get_redis()
        cached = await redis.get(_SCHEMES_CACHE_KEY)
        if cached:
            data = json.loads(cached.decode() if isinstance(cached, bytes) else cached)
            _MEMORY_SCHEMES = data
            return data
    except Exception:
        pass

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(_SCHEMES_URL)
        resp.raise_for_status()
        raw_rows = resp.json().get("data") or []
        schemes = [
            {"scheme_code": str(r[0]).strip(), "scheme_name": str(r[1]).strip()}
            for r in raw_rows
            if isinstance(r, (list, tuple)) and len(r) >= 2
        ]
        _MEMORY_SCHEMES = schemes
        try:
            from api.core.redis import get_redis
            redis = await get_redis()
            await redis.setex(_SCHEMES_CACHE_KEY, _SCHEMES_TTL_SECONDS, json.dumps(schemes))
        except Exception:
            pass
        return schemes
    except Exception:
        if _MEMORY_SCHEMES:
            return _MEMORY_SCHEMES
        raise


async def resolve_scheme_code(scheme_name: str) -> str | None:
    """Match a full NPS scheme name to its SMxxxxxx code via npsnav.in catalog."""
    target = normalize_scheme_name(scheme_name)
    if not target:
        return None
    try:
        schemes = await fetch_nps_schemes()
    except Exception:
        return None
    for s in schemes:
        if normalize_scheme_name(s["scheme_name"]) == target:
            return s["scheme_code"]
    for s in schemes:
        cand = normalize_scheme_name(s["scheme_name"])
        if target in cand or cand in target:
            return s["scheme_code"]
    return None


async def fetch_scheme_nav(scheme_code: str) -> dict[str, Any]:
    """Fetch detailed NAV & trailing returns for `scheme_code` from npsnav.in."""
    from urllib.parse import quote
    code = scheme_code.strip().upper()
    if not code or not all(c.isalnum() or c in "-_" for c in code):
        raise ValueError(f"Invalid NPS scheme_code: {scheme_code!r}")
    cache_key = f"finos:nps:nav:{code}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(_DETAILED_URL.format(code=quote(code, safe="")))
        resp.raise_for_status()
        data = resp.json()
        nav = Decimal(str(data["NAV"]))
        raw_date = str(data.get("Last Updated") or "").strip()
        try:
            as_of = datetime.strptime(raw_date, "%d-%m-%Y").date()
        except ValueError:
            as_of = date.today()
        result = {
            "scheme_code": code,
            "scheme_name": data.get("Scheme Name") or code,
            "pfm_name": data.get("PFM Name"),
            "nav": str(nav),
            "as_of": str(as_of),
            "returns": {
                k.replace(" Return", ""): data.get(k)
                for k in ("1D Return", "1W Return", "1M Return", "6M Return", "1Y Return", "3Y Return", "5Y Return")
                if data.get(k)
            },
        }
        try:
            from api.core.redis import get_redis
            redis = await get_redis()
            await redis.setex(cache_key, _NAV_TTL_SECONDS, json.dumps(result))
        except Exception:
            pass
        return result
    except Exception:
        try:
            from api.core.redis import get_redis
            redis = await get_redis()
            cached = await redis.get(cache_key)
            if cached:
                return json.loads(cached.decode() if isinstance(cached, bytes) else cached)
        except Exception:
            pass
        raise


async def apply_nps_auto_valuation(
    session: AsyncSession,
    holding: Holding,
    nav_info: dict[str, Any] | None = None,
) -> Decimal:
    """Reprice an NPS scheme holding from live npsnav.in NAV * units."""
    meta = dict(holding.metadata_ or {})
    scheme_code = str(meta.get("scheme_code") or "").strip().upper()
    units = Decimal(str(meta.get("units") or meta.get("quantity") or 0))
    if not scheme_code:
        raise ValueError("Holding has no scheme_code set")
    if units <= 0:
        raise ValueError("Holding has no units set")

    info = nav_info or await fetch_scheme_nav(scheme_code)
    nav = Decimal(str(info["nav"]))
    as_of = date.fromisoformat(str(info["as_of"]))
    value = (units * nav).quantize(Decimal("0.01"))

    meta["units"] = float(units)
    meta["quantity"] = float(units)
    meta["unit_price"] = float(nav)
    meta["nav_date"] = str(as_of)
    if info.get("returns"):
        meta["returns"] = info["returns"]
    holding.metadata_ = meta

    await upsert_holding_valuation(session, holding.id, as_of, value, source="npsnav_api")
    return value


async def run_nps_nav_job() -> None:
    """Daily APScheduler job: reprice all NPS holdings that have scheme_code + units."""
    from api.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(Holding).where(Holding.holding_type == "nps", Holding.is_active)
        )
        holdings = [
            h for h in res.scalars()
            if (h.metadata_ or {}).get("scheme_code") and ((h.metadata_ or {}).get("units") or (h.metadata_ or {}).get("quantity"))
        ]
        if not holdings:
            return

        codes = {str(h.metadata_["scheme_code"]).strip().upper() for h in holdings}
        nav_by_code: dict[str, dict[str, Any]] = {}
        for code in codes:
            try:
                nav_by_code[code] = await fetch_scheme_nav(code)
            except Exception:
                logger.warning("nps nav job: failed to fetch %s", code)

        priced = 0
        for h in holdings:
            code = str(h.metadata_["scheme_code"]).strip().upper()
            info = nav_by_code.get(code)
            if not info:
                continue
            try:
                await apply_nps_auto_valuation(db, h, nav_info=info)
                priced += 1
            except Exception:
                logger.exception("nps nav job: failed for holding %s", h.id)

        if priced:
            await db.commit()
        logger.info("nps nav job: priced %d NPS holding(s)", priced)
