"""
Precious metals (Gold & Silver) sync helpers:
  - sync_mmtc_pamp_invoice: idempotent upsert of MMTC-PAMP / Paytm Digital Gold & Silver PDF invoices
  - add_metal_purchase: manual purchase/SIP addition updating grams, invested_value, average_price, and live valuation
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.services.gold_price import apply_auto_valuation
from parsers.mmtc_pamp_pdf import ParsedMetalInvoice


async def _find_digital_metal_holding(
    session: AsyncSession, person_id: UUID, metal: str, platform: str = "Paytm / MMTC-PAMP"
) -> Holding | None:
    res = await session.execute(
        select(Holding).where(
            Holding.person_id == person_id,
            Holding.holding_type == "gold",
            Holding.is_active,
        )
    )
    for h in res.scalars():
        meta = h.metadata_ or {}
        h_metal = str(meta.get("metal") or "gold").lower()
        h_form = str(meta.get("form") or "").lower()
        h_plat = str(meta.get("platform") or "").lower()
        if h_metal == metal and (platform.lower() in h_plat or h_form == "digital"):
            return h
    return None


def _build_purchase_lot(
    grams: Decimal,
    total_cost_inr: Decimal,
    *,
    purchase_date: date | None = None,
    invoice_no: str | None = None,
    order_id: str | None = None,
    pre_tax_rate_per_gram: Decimal | None = None,
    source: str = "manual",
) -> dict:
    eff_rate = (total_cost_inr / grams).quantize(Decimal("0.01")) if grams > 0 else Decimal(0)
    return {
        "date": (purchase_date or date.today()).isoformat(),
        "grams": float(grams),
        "total_cost_inr": float(total_cost_inr.quantize(Decimal("0.01"))),
        "rate_per_gram": float(eff_rate),
        "pre_tax_rate_per_gram": float(pre_tax_rate_per_gram) if pre_tax_rate_per_gram is not None else None,
        "invoice_no": invoice_no,
        "order_id": order_id,
        "source": source,
    }


async def add_metal_purchase(
    session: AsyncSession,
    holding: Holding,
    grams: Decimal,
    total_cost_inr: Decimal,
    *,
    purchase_date: date | None = None,
    invoice_no: str | None = None,
    order_id: str | None = None,
    pre_tax_rate_per_gram: Decimal | None = None,
    source: str = "manual",
) -> Holding:
    """Increment grams + invested_value, append purchase lot, recompute average_price, and reprice live."""
    if grams <= 0:
        raise ValueError("grams must be positive")
    if total_cost_inr < 0:
        raise ValueError("total_cost_inr cannot be negative")

    meta = dict(holding.metadata_ or {})
    prev_grams = Decimal(str(meta.get("quantity_grams") or 0))
    prev_invested = Decimal(str(meta.get("invested_value") or 0))

    new_grams = prev_grams + grams
    new_invested = prev_invested + total_cost_inr
    avg_px = (new_invested / new_grams).quantize(Decimal("0.01")) if new_grams > 0 else Decimal(0)

    purchases = list(meta.get("purchases") or [])
    purchases.append(
        _build_purchase_lot(
            grams,
            total_cost_inr,
            purchase_date=purchase_date,
            invoice_no=invoice_no,
            order_id=order_id,
            pre_tax_rate_per_gram=pre_tax_rate_per_gram,
            source=source,
        )
    )
    purchases.sort(key=lambda x: str(x.get("date") or ""))

    meta["quantity_grams"] = float(new_grams)
    meta["quantity"] = float(new_grams)
    meta["invested_value"] = float(new_invested.quantize(Decimal("0.01")))
    meta["average_price"] = float(avg_px)
    meta["purchases"] = purchases
    holding.metadata_ = meta

    try:
        await apply_auto_valuation(session, holding)
    except Exception:
        pass

    await session.commit()
    await session.refresh(holding)
    return holding


async def sync_mmtc_pamp_invoice(
    session: AsyncSession,
    person_id: UUID,
    inv: ParsedMetalInvoice,
) -> dict:
    """Idempotently apply an MMTC-PAMP PDF invoice to the user's Digital Gold/Silver holding."""
    holding = await _find_digital_metal_holding(session, person_id, inv.metal)
    created = False

    if holding is None:
        title = "Paytm Digital Silver" if inv.metal == "silver" else "Paytm Digital Gold"
        holding = Holding(
            id=uuid.uuid4(),
            person_id=person_id,
            holding_type="gold",
            nickname=title,
            institution="MMTC-PAMP",
            currency="INR",
            is_asset=True,
            metadata_={
                "metal": inv.metal,
                "purity": inv.purity,
                "form": "Digital",
                "platform": "Paytm / MMTC-PAMP",
                "quantity_grams": 0.0,
                "invested_value": 0.0,
                "processed_invoices": [],
            },
        )
        session.add(holding)
        await session.flush()
        created = True

    meta = dict(holding.metadata_ or {})
    processed = list(meta.get("processed_invoices") or [])
    if inv.invoice_no in processed:
        return {
            "status": "duplicate",
            "holding_id": str(holding.id),
            "invoice_no": inv.invoice_no,
            "metal": inv.metal,
            "grams": float(inv.grams),
            "invested": float(inv.total_invoice_value),
        }

    processed.append(inv.invoice_no)
    meta["processed_invoices"] = processed
    holding.metadata_ = meta

    await add_metal_purchase(
        session,
        holding,
        inv.grams,
        inv.total_invoice_value,
        purchase_date=inv.invoice_date,
        invoice_no=inv.invoice_no,
        order_id=inv.order_id,
        pre_tax_rate_per_gram=inv.rate_per_gram,
        source="invoice",
    )
    return {
        "status": "created" if created else "updated",
        "holding_id": str(holding.id),
        "invoice_no": inv.invoice_no,
        "metal": inv.metal,
        "grams": float(inv.grams),
        "invested": float(inv.total_invoice_value),
    }
