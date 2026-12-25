"""
Sync parsed Protean (NSDL CRA) NPS statements into FinOS holdings + valuations.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from api.services.nps_nav import resolve_scheme_code
from parsers.nps_statement_pdf import ParsedNPSStatement

logger = logging.getLogger(__name__)


async def _find_nps_holding(
    session: AsyncSession,
    person_id: UUID,
    pran_last4: str,
    tier: str,
    scheme_code: str | None,
    scheme_name: str,
) -> Holding | None:
    res = await session.execute(
        select(Holding).where(
            Holding.person_id == person_id,
            Holding.holding_type == "nps",
            Holding.is_active,
        )
    )
    for h in res.scalars():
        m = h.metadata_ or {}
        if scheme_code and str(m.get("scheme_code") or "").upper() == scheme_code.upper():
            if not m.get("pran_last4") or m.get("pran_last4") == pran_last4:
                return h
        if m.get("pran_last4") == pran_last4 and (m.get("tier") or "Tier I") == tier:
            if h.nickname.upper() == scheme_name.upper():
                return h
    return None


async def sync_nps_statement(
    session: AsyncSession,
    person_id: UUID,
    parsed: ParsedNPSStatement,
) -> dict:
    """Upsert per-scheme NPS holdings from a parsed Protean statement."""
    pran_last4 = parsed.pran[-4:]
    created = updated = 0

    for s in parsed.schemes:
        scheme_code = await resolve_scheme_code(s.scheme_name)

        # Allocate total contribution across schemes by allocation_pct (or value share)
        invested = Decimal(0)
        if parsed.total_contribution > 0:
            if s.allocation_pct is not None:
                invested = (parsed.total_contribution * s.allocation_pct / Decimal("100")).quantize(Decimal("0.01"))
            elif parsed.total_value > 0:
                invested = (parsed.total_contribution * s.value / parsed.total_value).quantize(Decimal("0.01"))

        avg_nav = (invested / s.units).quantize(Decimal("0.0001")) if s.units > 0 and invested > 0 else Decimal(0)

        meta = {
            "scheme_code": scheme_code,
            "scheme_name": s.scheme_name,
            "asset_class": s.asset_class,
            "tier": parsed.tier,
            "pran_last4": pran_last4,
            "account_number": parsed.pran,
            "units": float(s.units),
            "quantity": float(s.units),
            "unit_price": float(s.nav),
            "average_price": float(avg_nav),
            "invested_value": float(invested),
            "nav_date": str(parsed.as_of_date),
            "xirr": parsed.xirr,
            "source": "nps_statement",
        }

        holding = await _find_nps_holding(
            session, person_id, pran_last4, parsed.tier, scheme_code, s.scheme_name
        )
        if holding is not None:
            existing_meta = dict(holding.metadata_ or {})
            # Never clobber a known invested_value / average_price / xirr with 0 / None
            if invested <= 0 and float(existing_meta.get("invested_value") or 0) > 0:
                meta["invested_value"] = existing_meta["invested_value"]
                meta["average_price"] = existing_meta.get("average_price") or meta["average_price"]
            if parsed.xirr is None and existing_meta.get("xirr") is not None:
                meta["xirr"] = existing_meta["xirr"]
            if "returns" in existing_meta and "returns" not in meta:
                meta["returns"] = existing_meta["returns"]
            existing_meta.update(meta)
            meta = existing_meta

        if holding is None:
            holding = Holding(
                id=uuid.uuid4(),
                person_id=person_id,
                holding_type="nps",
                nickname=s.scheme_name,
                institution="Protean CRA",
                currency="INR",
                is_asset=True,
                metadata_=meta,
            )
            session.add(holding)
            await session.flush()
            created += 1
        else:
            holding.institution = holding.institution or "Protean CRA"
            holding.metadata_ = meta
            updated += 1

        await upsert_holding_valuation(
            session, holding.id, parsed.as_of_date, s.value, source="nps_statement"
        )

    await session.commit()
    logger.info(
        "NPS statement sync: pran=••••%s schemes=%d created=%d updated=%d",
        pran_last4, len(parsed.schemes), created, updated,
    )
    return {
        "pran_last4": pran_last4,
        "tier": parsed.tier,
        "as_of": str(parsed.as_of_date),
        "schemes_count": len(parsed.schemes),
        "created": created,
        "updated": updated,
        "total_value": float(parsed.total_value),
        "total_contribution": float(parsed.total_contribution),
        "xirr": parsed.xirr,
    }
