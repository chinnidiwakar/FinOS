"""
Groww investment sync.

Parses the raw JSON from the Groww MCP get_equity_portfolio_holdings call
and upserts into the FinOS DB:
  - holdings  (type=stock, one row per ISIN, matched by metadata->>'isin')
  - holding_valuations  (one row per holding per date)

Called from api/routes/v1/sync.py when the user triggers a manual sync.
"""

import logging
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.holding_reconcile import merge_metadata, reconcile_provider_holdings

logger = logging.getLogger(__name__)


# ── Amount parser ─────────────────────────────────────────────────────────────

_MULTIPLIERS = {
    "crores":    Decimal("10000000"),
    "lakhs":     Decimal("100000"),
    "thousands": Decimal("1000"),
}


def parse_groww_amount(s: str | None) -> Decimal:
    """
    Parse Groww's human-readable amounts:
        "3.19 Thousands" → 3190
        "2.13 Lakhs"     → 213000
        "-866.5"         → -866.5
        "0" / None       → 0
    """
    if not s or str(s).strip() in ("0", "", "null", "None"):
        return Decimal(0)
    s = str(s).strip()
    lower = s.lower()
    for suffix, mult in _MULTIPLIERS.items():
        if suffix in lower:
            num_str = lower.replace(suffix, "").strip()
            try:
                return Decimal(num_str) * mult
            except InvalidOperation:
                return Decimal(0)
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return Decimal(0)


def parse_pnl_percent(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace("%", "").strip())
    except ValueError:
        return None


# ── DB helpers ────────────────────────────────────────────────────────────────

def _holding_type_from_isin(isin: str) -> str:
    """
    Indian ISINs:
      INE... = equity shares  → 'stock'
      INF... = mutual fund units / ETFs → 'etf'
    """
    return "etf" if isin.upper().startswith("INF") else "stock"


async def _find_holding_by_isin(
    session: AsyncSession, person_id: UUID, isin: str
) -> Holding | None:
    """Look up a holding by ISIN in metadata (matches both stock and ETF types)."""
    result = await session.execute(
        text("""
            SELECT id FROM holdings
            WHERE person_id = :person_id
              AND holding_type IN ('stock', 'etf')
              AND metadata->>'isin' = :isin
            LIMIT 1
        """),
        {"person_id": str(person_id), "isin": isin},
    )
    row = result.fetchone()
    if row is None:
        return None
    from sqlalchemy import select
    from api.models.holdings import Holding as H
    r2 = await session.execute(select(H).where(H.id == row[0]))
    return r2.scalar_one_or_none()


async def _create_stock_holding(
    session: AsyncSession,
    person_id: UUID,
    isin: str,
    symbol: str | None,
    title: str | None,
    metadata: dict,
) -> Holding:
    nickname = title or (f"{symbol} (stock)" if symbol else f"Unknown ({isin[-6:]})")
    holding = Holding(
        id=uuid.uuid4(),
        person_id=person_id,
        holding_type="stock",
        nickname=nickname,
        institution="Groww",
        currency="INR",
        is_asset=True,
        metadata_=metadata,
    )
    session.add(holding)
    await session.flush()   # get the ID without committing
    return holding


# ── Main sync function ────────────────────────────────────────────────────────

async def sync_groww_portfolio(
    session: AsyncSession,
    person_id: UUID,
    portfolio: dict[str, Any],
    as_of: date | None = None,
) -> dict:
    """
    Upsert all holdings from a Groww portfolio response.

    portfolio — the raw dict from get_equity_portfolio_holdings["result"]
    Returns summary counts.
    """
    if as_of is None:
        as_of = date.today()

    holdings_data: list[dict] = portfolio.get("holdings", [])
    created = updated = skipped = 0
    malformed = False
    seen_ids: set[UUID] = set()

    if not isinstance(holdings_data, list):
        holdings_data = []
        malformed = True

    for row in holdings_data:
        if not isinstance(row, dict):
            skipped += 1
            malformed = True
            continue
        isin: str | None = row.get("symbol_isin")
        if not isin:
            skipped += 1
            malformed = True
            continue

        symbol:  str | None = row.get("trading_symbol")
        title:   str | None = row.get("title")
        qty      = float(row.get("quantity") or 0)
        avg_px   = float(row.get("average_price") or 0)
        invested = parse_groww_amount(row.get("invested_value"))
        current  = parse_groww_amount(row.get("current_value")) if row.get("current_value") else None
        pnl      = parse_groww_amount(row.get("p&l")) if row.get("p&l") else None
        pnl_pct  = parse_pnl_percent(row.get("p&l_percent"))

        new_meta = {
            "isin":           isin,
            "trading_symbol": symbol,
            "quantity":       qty,
            "average_price":  avg_px,
            "invested_value": float(invested),
            "source":         "groww",
        }
        if pnl is not None:
            new_meta["pnl"] = float(pnl)
        if pnl_pct is not None:
            new_meta["pnl_pct"] = pnl_pct
        new_meta = merge_metadata({}, new_meta, "groww")

        h_type = _holding_type_from_isin(isin)

        # Find or create the holding
        holding = await _find_holding_by_isin(session, person_id, isin)
        if holding is None:
            holding = await _create_stock_holding(session, person_id, isin, symbol, title, new_meta)
            holding.holding_type = h_type   # correct ETFs at creation
            created += 1
        else:
            holding.holding_type = h_type   # correct any previously mis-typed ETFs
            # Refresh metadata (quantity changes, avg_price changes after new buys)
            holding.metadata_ = merge_metadata(holding.metadata_ or {}, new_meta, "groww")
            if symbol and not holding.nickname.startswith("Unknown"):
                pass  # keep existing nickname
            elif title:
                holding.nickname = title
            updated += 1
        seen_ids.add(holding.id)

        # Upsert today's valuation (only if we have a current value)
        if current is not None and current > 0:
            await upsert_holding_valuation(session, holding.id, as_of, current, source="groww")

    await session.commit()

    deactivated = reactivated = 0
    try:
        recon = await reconcile_provider_holdings(
            session,
            person_id,
            provider="groww",
            holding_types=("stock", "etf"),
            seen_holding_ids=seen_ids,
            malformed=malformed,
            payload_has_rows=bool(holdings_data),
        )
        deactivated = recon["deactivated"]
        reactivated = recon["reactivated"]
    except Exception:
        logger.exception("Groww sync: holding reconciliation failed for person %s", person_id)
        try:
            await session.rollback()
        except Exception:
            pass

    total_invested = parse_groww_amount(portfolio.get("total_invested_value"))
    total_current  = parse_groww_amount(portfolio.get("total_current_value"))

    logger.info(
        "Groww sync: created=%d updated=%d skipped=%d deactivated=%d reactivated=%d invested=%.0f current=%.0f",
        created, updated, skipped, deactivated, reactivated, total_invested, total_current,
    )
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "deactivated": deactivated,
        "reactivated": reactivated,
        "as_of":   str(as_of),
        "total_invested": float(total_invested),
        "total_current":  float(total_current),
        "total_pnl":      float(total_current - total_invested),
    }
