"""
Groww Trading API sync — authenticates via TOTP and fetches equity holdings.

Unlike the MCP-based groww_sync.py (which expects pre-fetched JSON from the
IndMoney MCP tool), this hits the live Groww Trading API directly:
  1. Generate a TOTP from the stored secret
  2. Exchange TOTP token + OTP for a short-lived access token
  3. Fetch holdings via get_holdings_for_user()
  4. Fetch current LTPs via Groww's own charting web API (same endpoint
     their web app uses — no separate permission tier required)
  5. Delegate upsert to the existing sync_groww_portfolio()

The portfolio dict we build matches what sync_groww_portfolio() already
expects from the MCP format (symbol_isin, quantity, average_price, etc.)
so no changes are needed there.
"""

import logging
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


_GROWW_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "x-app-id": "growwWeb",
    "x-platform": "web",
    "x-device-type": "desktop",
}


async def _fetch_ltps_groww(symbols: list[str]) -> dict[str, float]:
    """
    Fetch LTPs from Groww's own charting API (same endpoint their web app uses).
    Fires all requests concurrently via asyncio.gather.
    Returns {trading_symbol: ltp} — missing/erroring symbols are skipped.
    """
    import asyncio
    import httpx

    if not symbols:
        return {}

    async def _fetch_one(client: httpx.AsyncClient, sym: str) -> tuple[str, float]:
        r = await client.get(
            f"https://groww.in/v1/api/charting_service/v2/chart/delayed/exchange/NSE/segment/CASH/{sym}/daily",
            params={"intervalInMinutes": 1, "minimal": "true"},
            headers=_GROWW_HEADERS,
            timeout=15,
        )
        candles = r.json().get("candles", [])
        if not candles:
            raise ValueError("no candles")
        return sym, float(candles[-1][1])

    ltp_map: dict[str, float] = {}
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *[_fetch_one(client, s) for s in symbols],
            return_exceptions=True,
        )
    for sym, result in zip(symbols, results):
        if isinstance(result, Exception):
            logger.debug("groww_api_sync: no price for %s — %s", sym, result)
        else:
            _, price = result
            ltp_map[sym] = price

    return ltp_map


def _build_portfolio_dict(holdings: list[dict], ltp_map: dict[str, float]) -> dict:
    """Convert Groww API holdings + LTP map to the format sync_groww_portfolio expects."""
    rows = []
    total_invested = 0.0
    total_current = 0.0

    for h in holdings:
        isin: str = h.get("isin", "")
        symbol: str = h.get("trading_symbol", "")
        qty = float(h.get("quantity") or 0)
        avg_px = float(h.get("average_price") or 0)
        ltp = ltp_map.get(symbol) or ltp_map.get(isin) or 0.0

        invested = round(qty * avg_px, 2)
        current = round(qty * ltp, 2) if ltp > 0 else None

        total_invested += invested
        if current:
            total_current += current

        rows.append({
            "symbol_isin":    isin,
            "trading_symbol": symbol,
            "title":          symbol,
            "quantity":       qty,
            "average_price":  avg_px,
            "invested_value": str(invested),
            "current_value":  str(current) if current else None,
        })

    return {
        "holdings":            rows,
        "total_invested_value": str(round(total_invested, 2)),
        "total_current_value":  str(round(total_current, 2)),
    }


async def sync_groww_api(
    session: AsyncSession,
    person_id: UUID,
    totp_token: str,
    totp_secret: str,
    as_of: date | None = None,
) -> dict:
    """
    Full sync: auth → fetch holdings → fetch LTPs → upsert.
    Returns the same SyncResult dict as sync_groww_portfolio.
    """
    try:
        import pyotp
        from growwapi import GrowwAPI
    except ImportError as e:
        raise RuntimeError("growwapi / pyotp not installed — run: pip install growwapi pyotp") from e

    totp = pyotp.TOTP(totp_secret).now()
    logger.info("groww_api_sync: authenticating for person %s", person_id)

    access_token = GrowwAPI.get_access_token(api_key=totp_token, totp=totp)
    groww = GrowwAPI(access_token)

    holdings_resp = groww.get_holdings_for_user()
    holdings: list[dict] = holdings_resp.get("holdings", [])
    logger.info("groww_api_sync: fetched %d holdings", len(holdings))

    symbols = [h["trading_symbol"] for h in holdings if h.get("trading_symbol")]
    ltp_map = await _fetch_ltps_groww(symbols)
    if symbols and not ltp_map:
        # Total failure (0/N) is the silent-gap shape that's bitten before —
        # holdings still sync with their last-known valuation, but nobody
        # notices prices stopped updating unless this is loud.
        logger.warning("groww_api_sync: got 0/%d prices from Groww — all symbols failed", len(symbols))
    else:
        logger.info("groww_api_sync: got prices for %d/%d symbols from Groww",
                    len(ltp_map), len(symbols))

    portfolio = _build_portfolio_dict(holdings, ltp_map)

    from sync.groww_sync import sync_groww_portfolio
    return await sync_groww_portfolio(session, person_id, portfolio, as_of=as_of or date.today())
