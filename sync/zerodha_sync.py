"""
Zerodha Kite Connect v3 sync — authenticates via Kite Connect login flow
(per-user api_key + api_secret) and syncs both:
  - Equity / ETF holdings  (GET /portfolio/holdings) -> holding_type 'stock' | 'etf'
  - Coin Mutual Funds      (GET /mf/holdings)        -> holding_type 'mutual_fund'

Stocks/ETFs and Mutual Funds are stored under strictly separate holding_types
so they never merge or collide. Zero-quantity (sold) positions are skipped.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.holding_reconcile import merge_metadata, reconcile_provider_holdings

logger = logging.getLogger(__name__)

_KITE_LOGIN_URL = "https://kite.zerodha.com/connect/login"
_KITE_API_BASE = "https://api.kite.trade"
_KITE_HEADERS = {"X-Kite-Version": "3"}


class ZerodhaTokenExpiredError(Exception):
    """Raised when Kite Connect rejects the access_token (daily expiry / revoked)."""


def build_login_url(api_key: str, state: str) -> str:
    """Return the Kite Connect v3 login URL with state passed via redirect_params."""
    redirect_params = urlencode({"state": state})
    return f"{_KITE_LOGIN_URL}?v=3&api_key={quote(api_key)}&redirect_params={quote(redirect_params)}"


async def exchange_request_token(
    api_key: str, api_secret: str, request_token: str
) -> dict[str, Any]:
    """Exchange a one-time Kite request_token for a daily access_token."""
    checksum = hashlib.sha256(
        f"{api_key}{request_token}{api_secret}".encode("utf-8")
    ).hexdigest()
    async with httpx.AsyncClient(timeout=15) as http:
        resp = await http.post(
            f"{_KITE_API_BASE}/session/token",
            headers=_KITE_HEADERS,
            data={
                "api_key": api_key,
                "request_token": request_token,
                "checksum": checksum,
            },
        )
    resp.raise_for_status()
    payload = resp.json()
    data = payload.get("data") or {}
    if not data.get("access_token"):
        raise ValueError(payload.get("message") or "Kite session exchange returned no access_token")
    return data


async def _kite_get(
    http: httpx.AsyncClient, path: str, api_key: str, access_token: str
) -> list[dict[str, Any]]:
    resp = await http.get(
        f"{_KITE_API_BASE}{path}",
        headers={
            **_KITE_HEADERS,
            "Authorization": f"token {api_key}:{access_token}",
        },
    )
    if resp.status_code in (401, 403):
        raise ZerodhaTokenExpiredError("Zerodha session expired — reconnect via Kite login")
    if resp.status_code >= 400:
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if body.get("error_type") == "TokenException":
            raise ZerodhaTokenExpiredError("Zerodha session expired — reconnect via Kite login")
        resp.raise_for_status()
    return (resp.json().get("data") or [])


async def _find_equity_holding(
    session: AsyncSession, person_id: UUID, isin: str, symbol: str
) -> Holding | None:
    if isin:
        r = await session.execute(
            text("""
                SELECT id FROM holdings
                WHERE person_id = :pid
                  AND holding_type IN ('stock', 'etf')
                  AND metadata->>'isin' = :isin
                LIMIT 1
            """),
            {"pid": str(person_id), "isin": isin},
        )
        row = r.first()
        if row:
            return await session.get(Holding, row[0])
    if symbol:
        r = await session.execute(
            text("""
                SELECT id FROM holdings
                WHERE person_id = :pid
                  AND holding_type IN ('stock', 'etf')
                  AND metadata->>'trading_symbol' = :sym
                  AND institution = 'Zerodha'
                LIMIT 1
            """),
            {"pid": str(person_id), "sym": symbol},
        )
        row = r.first()
        if row:
            return await session.get(Holding, row[0])
    return None


async def _find_mf_holding(
    session: AsyncSession, person_id: UUID, dedup_key: str
) -> Holding | None:
    r = await session.execute(
        text("""
            SELECT id FROM holdings
            WHERE person_id = :pid
              AND holding_type = 'mutual_fund'
              AND (metadata->>'isin' = :k OR metadata->>'investment_code' = :k)
            LIMIT 1
        """),
        {"pid": str(person_id), "k": dedup_key},
    )
    row = r.first()
    return await session.get(Holding, row[0]) if row else None


async def sync_zerodha(
    session: AsyncSession,
    person_id: UUID,
    as_of: date | None = None,
) -> dict[str, Any]:
    """
    Sync Zerodha equity/ETF holdings and Coin mutual fund holdings for `person_id`.
    Raises ZerodhaTokenExpiredError if the access token is missing/expired (and
    clears the stale access_token so UI prompts reconnect).
    """
    from api.repos import connector_settings as repo

    if as_of is None:
        as_of = date.today()

    api_key = await repo.get(session, person_id, "zerodha", "api_key")
    api_secret = await repo.get(session, person_id, "zerodha", "api_secret")
    access_token = await repo.get(session, person_id, "zerodha", "access_token")
    if not api_key or not api_secret:
        raise ValueError("Zerodha API key and secret are not configured")
    if not access_token:
        raise ZerodhaTokenExpiredError("Zerodha not connected — log in with Kite first")

    try:
        async with httpx.AsyncClient(timeout=20) as http:
            equity_rows = await _kite_get(http, "/portfolio/holdings", api_key, access_token)
            mf_rows = await _kite_get(http, "/mf/holdings", api_key, access_token)
    except ZerodhaTokenExpiredError:
        await repo.delete_keys(session, person_id, "zerodha", ["access_token"])
        raise

    created = updated = skipped = stocks_count = mf_count = 0
    total_invested = total_current = 0.0
    malformed_equity = malformed_mf = False
    seen_equity: set[UUID] = set()
    seen_mf: set[UUID] = set()

    # ── 1. Stocks & ETFs (/portfolio/holdings) ────────────────────────────────
    for row in equity_rows:
        if not isinstance(row, dict):
            skipped += 1
            malformed_equity = True
            continue
        try:
            qty = float(row.get("quantity") or 0) + float(row.get("t1_quantity") or 0)
        except (TypeError, ValueError):
            skipped += 1
            malformed_equity = True
            continue
        # Zero quantity is a sold position (Kite keeps it in the payload) —
        # skipped here, and therefore deactivated by reconciliation below.
        if qty <= 0:
            skipped += 1
            continue

        isin = (row.get("isin") or "").strip()
        symbol = (row.get("tradingsymbol") or "").strip()
        if not isin and not symbol:
            skipped += 1
            malformed_equity = True
            continue

        try:
            avg_px = float(row.get("average_price") or 0)
            ltp = float(row.get("last_price") or 0)
        except (TypeError, ValueError):
            skipped += 1
            malformed_equity = True
            continue
        invested = round(qty * avg_px, 2)
        current = round(qty * ltp, 2) if ltp > 0 else 0.0
        pnl = float(row.get("pnl")) if row.get("pnl") is not None else round(current - invested, 2)
        pnl_pct = round((pnl / invested) * 100, 2) if invested > 0 else None

        h_type = "etf" if isin.upper().startswith("INF") else "stock"
        meta: dict[str, Any] = {
            "isin": isin or None,
            "trading_symbol": symbol,
            "exchange": row.get("exchange"),
            "quantity": qty,
            "average_price": avg_px,
            "unit_price": ltp,
            "invested_value": invested,
            "pnl": pnl,
            "source": "zerodha",
        }
        if pnl_pct is not None:
            meta["pnl_pct"] = pnl_pct

        holding = await _find_equity_holding(session, person_id, isin, symbol)
        if holding is None:
            holding = Holding(
                id=uuid.uuid4(),
                person_id=person_id,
                holding_type=h_type,
                nickname=symbol or isin,
                institution="Zerodha",
                currency="INR",
                is_asset=True,
                metadata_=merge_metadata({}, meta, "zerodha"),
            )
            session.add(holding)
            await session.flush()
            created += 1
        else:
            holding.holding_type = h_type
            holding.institution = "Zerodha"
            holding.metadata_ = merge_metadata(holding.metadata_ or {}, meta, "zerodha")
            updated += 1
        seen_equity.add(holding.id)

        if current > 0:
            await upsert_holding_valuation(
                session, holding.id, as_of, Decimal(str(current)), source="zerodha"
            )
        total_invested += invested
        total_current += current
        stocks_count += 1

    # ── 2. Coin Mutual Funds (/mf/holdings) ───────────────────────────────────
    for row in mf_rows:
        if not isinstance(row, dict):
            skipped += 1
            malformed_mf = True
            continue
        try:
            units = float(row.get("quantity") or 0)
        except (TypeError, ValueError):
            skipped += 1
            malformed_mf = True
            continue
        if units <= 0:
            skipped += 1
            continue

        folio = str(row.get("folio") or "").strip()
        tradingsymbol = str(row.get("tradingsymbol") or "").strip()
        fund_name = (row.get("fund") or tradingsymbol or "Mutual Fund").strip()
        if not folio and not tradingsymbol and not row.get("fund"):
            skipped += 1
            malformed_mf = True
            continue
        isin = tradingsymbol if tradingsymbol.upper().startswith("INF") else ""
        dedup_key = isin or f"zerodha:{folio}:{tradingsymbol or fund_name}"

        try:
            avg_nav = float(row.get("average_price") or 0)
            nav = float(row.get("last_price") or 0)
        except (TypeError, ValueError):
            skipped += 1
            malformed_mf = True
            continue
        invested = round(units * avg_nav, 2)
        current = round(units * nav, 2) if nav > 0 else 0.0
        nav_date = str(row.get("last_price_date") or as_of)
        try:
            datetime.strptime(nav_date, "%Y-%m-%d")
        except ValueError:
            nav_date = str(as_of)

        meta = {
            "isin": dedup_key,
            "investment_code": dedup_key,
            "folio_nos": [folio] if folio else [],
            "folio_no": folio,
            "units": units,
            "quantity": units,
            "unit_price": nav,
            "average_price": avg_nav,
            "invested_value": invested,
            "nav_date": nav_date,
            "registrar": "Zerodha Coin",
            "source": "zerodha",
        }

        holding = await _find_mf_holding(session, person_id, dedup_key)
        if holding is None:
            holding = Holding(
                id=uuid.uuid4(),
                person_id=person_id,
                holding_type="mutual_fund",
                nickname=fund_name,
                institution="Zerodha Coin",
                currency="INR",
                is_asset=True,
                metadata_=merge_metadata({}, meta, "zerodha"),
            )
            session.add(holding)
            await session.flush()
            created += 1
        else:
            holding.holding_type = "mutual_fund"
            holding.nickname = fund_name
            holding.institution = "Zerodha Coin"
            holding.metadata_ = merge_metadata(holding.metadata_ or {}, meta, "zerodha")
            updated += 1
        seen_mf.add(holding.id)

        if current > 0:
            await upsert_holding_valuation(
                session, holding.id, as_of, Decimal(str(current)), source="zerodha"
            )
        total_invested += invested
        total_current += current
        mf_count += 1

    await session.commit()

    deactivated = reactivated = 0
    for scope_types, seen_scope, malformed_scope, payload_rows in (
        (("stock", "etf"), seen_equity, malformed_equity, equity_rows),
        (("mutual_fund",), seen_mf, malformed_mf, mf_rows),
    ):
        try:
            recon = await reconcile_provider_holdings(
                session,
                person_id,
                provider="zerodha",
                holding_types=scope_types,
                seen_holding_ids=seen_scope,
                malformed=malformed_scope,
                payload_has_rows=bool(payload_rows),
            )
            deactivated += recon["deactivated"]
            reactivated += recon["reactivated"]
        except Exception:
            logger.exception(
                "Zerodha sync: reconciliation failed for person %s scope=%s",
                person_id, scope_types,
            )
            try:
                await session.rollback()
            except Exception:
                pass

    total_pnl = round(total_current - total_invested, 2)
    logger.info(
        "Zerodha sync: stocks=%d mf=%d created=%d updated=%d skipped=%d deactivated=%d",
        stocks_count, mf_count, created, updated, skipped, deactivated,
    )
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "deactivated": deactivated,
        "reactivated": reactivated,
        "stocks_count": stocks_count,
        "mf_count": mf_count,
        "as_of": str(as_of),
        "total_invested": round(total_invested, 2),
        "total_current": round(total_current, 2),
        "total_pnl": total_pnl,
    }
