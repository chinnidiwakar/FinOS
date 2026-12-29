"""
IndMoney sync for mutual funds and US stocks.

Both share the same data shape from networth_holdings:
  investment_code, investment, invested_amount, market_value,
  total_pnl, pnl_per, total_units, unit_price, broker, assetclass_l2

Called from api/routes/v1/sync.py on manual trigger.
"""

import logging
import uuid
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.holding_reconcile import merge_metadata, reconcile_provider_holdings

logger = logging.getLogger(__name__)

_SUBTYPE_MAP = {
    "Equity":        "Equity",
    "Liquid":        "Liquid / Debt",
    "Debt":          "Liquid / Debt",
    "Gold":          "Gold",
    "Hybrid":        "Hybrid",
    "International": "International",
    "Index":         "Index",
    "Global Equity": "Global Equity",
}


# ── Shared DB helpers ─────────────────────────────────────────────────────────

async def _find_by_code(
    session: AsyncSession, person_id: UUID, code: str, holding_type: str
) -> Holding | None:
    result = await session.execute(
        text("""
            SELECT id FROM holdings
            WHERE person_id = :person_id
              AND holding_type = :htype
              AND metadata->>'investment_code' = :code
            LIMIT 1
        """),
        {"person_id": str(person_id), "code": code, "htype": holding_type},
    )
    row = result.fetchone()
    if row is None:
        return None
    from sqlalchemy import select
    from api.models.holdings import Holding as H
    r2 = await session.execute(select(H).where(H.id == row[0]))
    return r2.scalar_one_or_none()


def _build_meta(h: dict) -> dict:
    inv_code = str(h.get("investment_code", ""))
    return {
        "investment_code": inv_code,
        # For Indian MFs investment_code == ISIN; store explicitly so CAMS
        # sync can find this holding by ISIN on a cross-source dedup.
        "isin":            str(h.get("isin", inv_code)),
        "quantity":        float(h.get("total_units") or 0),   # alias for consistency
        "units":           float(h.get("total_units") or 0),
        "unit_price":      float(h.get("unit_price") or 0),
        "invested_value":  float(h.get("invested_amount") or 0),
        "pnl":             float(h.get("total_pnl") or 0),
        "pnl_pct":         float(h.get("pnl_per") or 0),
        "broker":          "" if str(h.get("broker", "")).isdigit() else h.get("broker", ""),
        "subtype":         _SUBTYPE_MAP.get(
                               h.get("assetclass_l2", ""),
                               h.get("assetclass_l2", "")
                           ),
        "market_cap":      h.get("market_cap", ""),
        "source":          "indmoney",
    }


async def _sync_indmoney(
    session: AsyncSession,
    person_id: UUID,
    holdings_data: list[dict[str, Any]],
    holding_type: str,        # "mutual_fund" or "us_stock"
    as_of: date | None,
    label: str,
    reconcile: bool = True,
) -> dict:
    if as_of is None:
        as_of = date.today()

    if not isinstance(holdings_data, list):
        holdings_data = []
    malformed = False

    # Deduplicate by investment_code (same stock/fund may appear across brokers)
    merged: dict[str, dict] = {}
    for h in holdings_data:
        if not isinstance(h, dict):
            malformed = True
            continue
        code = str(h.get("investment_code", ""))
        if not code:
            malformed = True
            continue
        if code not in merged:
            merged[code] = dict(h)
        else:
            ex = merged[code]
            ex["market_value"]    = (ex.get("market_value") or 0)    + (h.get("market_value") or 0)
            ex["invested_amount"] = (ex.get("invested_amount") or 0) + (h.get("invested_amount") or 0)
            ex["total_units"]     = (ex.get("total_units") or 0)     + (h.get("total_units") or 0)
            ex["total_pnl"]       = (ex.get("total_pnl") or 0)       + (h.get("total_pnl") or 0)
            ex["broker"]          = f"{ex.get('broker', '')} + {h.get('broker', '')}"

    created = updated = 0
    total_invested = total_current = 0.0
    seen_ids: set[UUID] = set()

    for code, h in merged.items():
        name       = h.get("investment", f"{label} {code}")
        market_val = Decimal(str(h.get("market_value") or 0))
        meta       = _build_meta(h)

        total_invested += float(h.get("invested_amount") or 0)
        total_current  += float(market_val)

        holding = await _find_by_code(session, person_id, code, holding_type)
        if holding is None:
            holding = Holding(
                id=uuid.uuid4(),
                person_id=person_id,
                holding_type=holding_type,
                nickname=name,
                institution="IndMoney",
                currency="INR",
                is_asset=True,
                metadata_=merge_metadata({}, meta, "indmoney"),
            )
            session.add(holding)
            await session.flush()
            created += 1
        else:
            holding.nickname  = name
            holding.metadata_ = merge_metadata(holding.metadata_ or {}, meta, "indmoney")
            updated += 1
        seen_ids.add(holding.id)

        if market_val > 0:
            await upsert_holding_valuation(session, holding.id, as_of, market_val, source="indmoney")

    await session.commit()

    deactivated = reactivated = 0
    if reconcile:
        try:
            recon = await reconcile_provider_holdings(
                session,
                person_id,
                provider="indmoney",
                holding_types=(holding_type,),
                seen_holding_ids=seen_ids,
                malformed=malformed,
                payload_has_rows=bool(holdings_data),
            )
            deactivated = recon["deactivated"]
            reactivated = recon["reactivated"]
        except Exception:
            logger.exception("%s sync: reconciliation failed for person %s", label, person_id)
            try:
                await session.rollback()
            except Exception:
                pass
    else:
        logger.debug("%s sync: reconciliation skipped (multiple connection scope)", label)

    total_pnl = total_current - total_invested
    logger.info("%s sync: created=%d updated=%d deactivated=%d invested=%.0f current=%.0f",
                label, created, updated, deactivated, total_invested, total_current)
    return {
        "created": created, "updated": updated, "skipped": 0,
        "deactivated": deactivated, "reactivated": reactivated,
        "as_of": str(as_of),
        "total_invested": total_invested,
        "total_current":  total_current,
        "total_pnl":      total_pnl,
    }


# ── Public entry points ───────────────────────────────────────────────────────

async def sync_indmoney_mf(
    session: AsyncSession, person_id: UUID,
    holdings_data: list[dict[str, Any]], as_of: date | None = None,
    reconcile: bool = True,
) -> dict:
    return await _sync_indmoney(session, person_id, holdings_data, "mutual_fund", as_of, "MF", reconcile)


async def sync_indmoney_us_stocks(
    session: AsyncSession, person_id: UUID,
    holdings_data: list[dict[str, Any]], as_of: date | None = None,
    reconcile: bool = True,
) -> dict:
    return await _sync_indmoney(session, person_id, holdings_data, "us_stock", as_of, "US Stock", reconcile)


async def sync_indmoney_nps(
    session: AsyncSession, person_id: UUID,
    holdings_data: list[dict[str, Any]], as_of: date | None = None,
    reconcile: bool = True,
) -> dict:
    return await _sync_indmoney(session, person_id, holdings_data, "nps", as_of, "NPS", reconcile)


async def sync_indmoney_ppf(
    session: AsyncSession, person_id: UUID,
    holdings_data: list[dict[str, Any]], as_of: date | None = None,
    reconcile: bool = True,
) -> dict:
    """
    Sync IndMoney PPF holdings — same flat shape as NPS
    (networth_holdings(asset_type="PPF"), one row per account, no per-unit detail).
    """
    return await _sync_indmoney(session, person_id, holdings_data, "ppf", as_of, "PPF", reconcile)
