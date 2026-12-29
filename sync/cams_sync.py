"""
CAMS CAS sync — upserts mutual fund holdings into holdings + holding_valuations.

Dedup key: ISIN (cross-source, bridges IndMoney holdings).
Multiple folios of the same ISIN are merged into one holding row.
Folio numbers are stored as a list in metadata['folio_nos'].

Cross-source dedup logic (_find_mf_holding):
  1. metadata->>'isin' = :isin          — finds previous CAMS-synced holdings
  2. metadata->>'investment_code' = :isin — finds IndMoney-synced holdings
     (IndMoney investment_code == ISIN for Indian mutual funds)
If either matches, the existing holding is updated in-place instead of
creating a duplicate.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.holding_reconcile import merge_metadata, reconcile_provider_holdings
from parsers.cams_cas_pdf import ParsedMFHolding

logger = logging.getLogger(__name__)


@dataclass
class _MergedHolding:
    isin: str
    folio_nos: list[str]
    scheme_name: str
    registrar: str
    cost_value: Decimal
    units: Decimal
    nav_date: date
    nav: Decimal
    market_value: Decimal


def _merge_by_isin(holdings: list[ParsedMFHolding]) -> list[_MergedHolding]:
    """Merge folios that share the same ISIN (same fund, multiple accounts)."""
    by_isin: dict[str, _MergedHolding] = {}
    for h in holdings:
        if h.isin not in by_isin:
            by_isin[h.isin] = _MergedHolding(
                isin=h.isin,
                folio_nos=[h.folio_no],
                scheme_name=h.scheme_name,
                registrar=h.registrar,
                cost_value=h.cost_value,
                units=h.units,
                nav_date=h.nav_date,
                nav=h.nav,
                market_value=h.market_value,
            )
        else:
            m = by_isin[h.isin]
            m.folio_nos.append(h.folio_no)
            m.cost_value   += h.cost_value
            m.units        += h.units
            m.market_value += h.market_value
    return list(by_isin.values())


async def _find_mf_holding(
    session: AsyncSession, person_id: UUID, isin: str
) -> Holding | None:
    """
    Find an existing mutual_fund holding by ISIN or investment_code.
    investment_code == ISIN for Indian MFs, so this bridges IndMoney holdings.
    """
    result = await session.execute(
        text("""
            SELECT id FROM holdings
            WHERE person_id    = :pid
              AND holding_type = 'mutual_fund'
              AND (
                metadata->>'isin'             = :isin
                OR metadata->>'investment_code' = :isin
              )
            LIMIT 1
        """),
        {"pid": str(person_id), "isin": isin},
    )
    row = result.fetchone()
    if row is None:
        return None
    r2 = await session.execute(select(Holding).where(Holding.id == row[0]))
    return r2.scalar_one_or_none()


def _build_meta(h: _MergedHolding, provider: str = "cams_cas") -> dict:
    avg_price = float(h.cost_value / h.units) if h.units > 0 else 0.0
    return {
        "isin":            h.isin,
        "investment_code": h.isin,       # IndMoney bridge: its dedup key == ISIN
        "folio_nos":       h.folio_nos,
        "folio_no":        h.folio_nos[0],  # primary folio (backward compat)
        "units":           float(h.units),
        "quantity":        float(h.units),  # alias read by portfolio view
        "unit_price":      float(h.nav),    # current NAV
        "average_price":   avg_price,
        "invested_value":  float(h.cost_value),
        "nav_date":        str(h.nav_date),
        "registrar":       h.registrar,
        "source":          provider,
    }


async def sync_cams_cas(
    session: AsyncSession,
    person_id: UUID,
    holdings: list[ParsedMFHolding],
    as_of: date,
    provider: str = "cams_cas",
) -> dict:
    merged = _merge_by_isin(holdings)
    created = updated = 0
    total_invested = total_current = 0.0
    seen_ids: set[UUID] = set()

    for h in merged:
        mktval = Decimal(str(h.market_value))
        meta   = _build_meta(h, provider=provider)
        total_invested += float(h.cost_value)
        total_current  += float(mktval)

        holding = await _find_mf_holding(session, person_id, h.isin)
        if holding is None:
            holding = Holding(
                id=uuid.uuid4(),
                person_id=person_id,
                holding_type="mutual_fund",
                nickname=h.scheme_name,
                institution=h.registrar,
                currency="INR",
                is_asset=True,
                metadata_=merge_metadata({}, meta, provider),
            )
            session.add(holding)
            await session.flush()
            created += 1
        else:
            holding.nickname   = h.scheme_name
            holding.institution = h.registrar
            holding.metadata_  = merge_metadata(holding.metadata_ or {}, meta, provider)
            updated += 1
        seen_ids.add(holding.id)

        await upsert_holding_valuation(
            session, holding.id, as_of, mktval, source=provider
        )

    await session.commit()

    deactivated = reactivated = 0
    try:
        recon = await reconcile_provider_holdings(
            session,
            person_id,
            provider=provider,
            holding_types=("mutual_fund",),
            seen_holding_ids=seen_ids,
            payload_has_rows=bool(holdings),
        )
        deactivated = recon["deactivated"]
        reactivated = recon["reactivated"]
    except Exception:
        logger.exception(
            "CAMS/MFCentral sync: reconciliation failed for person %s provider=%s",
            person_id, provider,
        )
        try:
            await session.rollback()
        except Exception:
            pass

    total_pnl = total_current - total_invested
    logger.info(
        "CAMS CAS sync: provider=%s created=%d updated=%d deactivated=%d invested=%.0f current=%.0f pnl=%.0f",
        provider, created, updated, deactivated, total_invested, total_current, total_pnl,
    )
    return {
        "created":        created,
        "updated":        updated,
        "skipped":        0,
        "deactivated":    deactivated,
        "reactivated":    reactivated,
        "as_of":          str(as_of),
        "total_invested": total_invested,
        "total_current":  total_current,
        "total_pnl":      total_pnl,
    }
