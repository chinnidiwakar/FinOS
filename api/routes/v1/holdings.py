import logging
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.repos import connections as connections_repo
from api.repos.holdings import (
    add_manual_valuation, create_holding, default_is_asset, delete_holding, get_holding,
    get_latest_valuations, holding_to_read, list_holdings, update_holding, validate_holding_type,
)
from api.services.fx import latest_rates_to_inr
from api.services.manual_prices import price_holding, should_reprice_holding
from api.services.net_worth import inr_value_for_holding
from api.schemas.holdings import HoldingCreate, HoldingRead, HoldingUpdate, HoldingValuationCreate
from api.services.email_ingest import build_client_for_connection, reconcile_unresolved
from api.services.gold_price import apply_auto_valuation, get_live_metal_rates, metal_quantity_grams
from api.services.nps_nav import apply_nps_auto_valuation, fetch_nps_schemes

logger = logging.getLogger(__name__)
router = APIRouter()


async def _with_balances(session, holdings: list[Holding]) -> list[HoldingRead]:
    snapshots = await get_latest_valuations(session, [h.id for h in holdings])
    rates = await latest_rates_to_inr(session)
    reads: list[HoldingRead] = []
    for h in holdings:
        snap = snapshots.get(h.id)
        inr = None
        missing = False
        if snap is not None:
            inr, missing = inr_value_for_holding(h, snap.value, rates)
        reads.append(holding_to_read(h, snap, current_balance_inr=inr, fx_missing=missing))
    return reads


@router.get("", response_model=list[HoldingRead])
async def get_holdings(
    db: DB,
    person_id: PersonID,
    accounts_only: bool = Query(default=False, description="Exclude investment holdings (stocks, MFs)"),
):
    return await _with_balances(
        db, await list_holdings(db, person_id, only_accounts=accounts_only)
    )


class SparklinePoint(BaseModel):
    date: date
    value: Decimal


@router.get("/sparklines", response_model=dict[str, list[SparklinePoint]])
async def get_holdings_sparklines(
    db: DB,
    person_id: PersonID,
    days: int = Query(default=90, ge=7, le=365),
):
    """Return compact balance history series per holding for sparkline charts (#7 from sure)."""
    from datetime import timedelta
    from sqlalchemy import select
    from api.models.holdings import HoldingValuation

    cutoff = date.today() - timedelta(days=days)
    holding_ids = (
        await db.execute(select(Holding.id).where(Holding.person_id == person_id))
    ).scalars().all()
    if not holding_ids:
        return {}
    rows = (
        await db.execute(
            select(HoldingValuation.holding_id, HoldingValuation.as_of_date, HoldingValuation.value)
            .where(
                HoldingValuation.holding_id.in_(holding_ids),
                HoldingValuation.as_of_date >= cutoff,
            )
            .order_by(HoldingValuation.holding_id.asc(), HoldingValuation.as_of_date.asc())
        )
    ).all()
    out: dict[str, list[SparklinePoint]] = {}
    for hid, as_of, val in rows:
        out.setdefault(str(hid), []).append(SparklinePoint(date=as_of, value=val))
    return out


class MetalPurchaseCreate(BaseModel):
    grams: float
    total_cost_inr: float
    purchase_date: date | None = None


@router.get("/metals/rates")
async def get_metals_rates(person_id: PersonID):
    try:
        return await get_live_metal_rates()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Couldn't fetch metal rates: {e}")


@router.post("/gold/upload-invoice")
async def upload_metal_invoice(
    db: DB,
    person_id: PersonID,
    file: UploadFile = File(...),
):
    from parsers.mmtc_pamp_pdf import parse_mmtc_pamp_invoice
    from sync.precious_metals_sync import sync_mmtc_pamp_invoice

    max_bytes = 20 * 1024 * 1024
    suffix = Path(file.filename or "invoice.pdf").suffix.lower() or ".pdf"
    if suffix != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF files are supported")
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        parsed = parse_mmtc_pamp_invoice(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    if parsed is None:
        raise HTTPException(
            status_code=400,
            detail="Unrecognized Digital Gold / Silver invoice PDF (supported: MMTC-PAMP, Paytm / Zarivault)",
        )
    return await sync_mmtc_pamp_invoice(db, person_id, parsed)


@router.get("/nps/schemes")
async def list_nps_schemes(person_id: PersonID, q: str = Query(default="")):
    try:
        schemes = await fetch_nps_schemes()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Couldn't fetch NPS schemes from npsnav.in: {e}")
    query = q.strip().lower()
    if query:
        schemes = [
            s for s in schemes
            if query in s["scheme_code"].lower() or query in s["scheme_name"].lower()
        ]
    return schemes[:50]


@router.post("/nps/refresh-all")
async def refresh_all_nps_navs(db: DB, person_id: PersonID):
    holdings = [
        h for h in await list_holdings(db, person_id)
        if h.holding_type == "nps" and h.is_active
        and (h.metadata_ or {}).get("scheme_code")
        and ((h.metadata_ or {}).get("units") or (h.metadata_ or {}).get("quantity"))
    ]
    updated = 0
    for h in holdings:
        try:
            await apply_nps_auto_valuation(db, h)
            updated += 1
        except Exception:
            logger.warning("nps/refresh-all: failed for holding %s", h.id, exc_info=True)
    if updated:
        await db.commit()
    return {"updated": updated}


@router.post("/nps/upload")
async def upload_nps_statement(
    db: DB,
    person_id: PersonID,
    file: UploadFile = File(...),
    password: str | None = Form(default=None),
):
    from parsers.nps_statement_pdf import parse_protean_nps_pdf
    from sync.nps_sync import sync_nps_statement

    max_bytes = 20 * 1024 * 1024
    suffix = Path(file.filename or "nps.pdf").suffix.lower() or ".pdf"
    if suffix != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF files are supported")
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        candidates: list[str | None] = []
        if password:
            candidates.append(password.strip())
        candidates.append(None)
        # Also try PRAN from filename if present (e.g. 1118808791_Oct2026.pdf)
        stem_digits = "".join(ch for ch in Path(file.filename or "").stem if ch.isdigit())
        if len(stem_digits) >= 8:
            candidates.append(stem_digits)
        # Also try DOB from statement_secrets if configured
        try:
            from api.repos.statement_secrets import get_dob
            dob = await get_dob(db, person_id)
            if dob:
                candidates.extend([dob.strftime("%d%m%Y"), dob.strftime("%d-%m-%Y")])
        except Exception:
            pass

        parsed = None
        for pw in candidates:
            parsed = parse_protean_nps_pdf(tmp_path, password=pw)
            if parsed is not None:
                break
    finally:
        tmp_path.unlink(missing_ok=True)

    if parsed is None:
        raise HTTPException(
            status_code=400,
            detail="Could not parse Protean NPS PDF (check password if the PDF is encrypted)",
        )
    return await sync_nps_statement(db, person_id, parsed)


@router.get("/{holding_id}", response_model=HoldingRead)
async def get_holding_by_id(holding_id: UUID, db: DB, person_id: PersonID):
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    return (await _with_balances(db, [h]))[0]


def _holding_last4(metadata: dict) -> str | None:
    """Mirrors how resolve_account() identifies an account: an explicit last4,
    or the tail of a savings account_number."""
    last4 = metadata.get("last4")
    if last4:
        return str(last4)
    acct = metadata.get("account_number")
    if acct and len(str(acct)) >= 4:
        return str(acct)[-4:]
    return None


async def _try_reconcile(db: AsyncSession, person_id: UUID, metadata: dict) -> int | None:
    """
    Best-effort: a newly-added account may already have a backlog of
    unresolved_account ingest events (e.g. added from the "Suggested accounts"
    card on /accounts). Recover them now rather than leaving them stuck until
    someone manually replays — non-fatal, never blocks account creation.
    """
    last4 = _holding_last4(metadata)
    if not last4:
        return None
    conns = [c for c in await connections_repo.list_for_person(db, person_id)
             if c.provider == "google" and c.status == "active"]
    if not conns:
        return None
    try:
        gmail_client = build_client_for_connection(conns[0])
        counts, _ = await reconcile_unresolved(db, gmail_client, person_id, last4=last4)
    except Exception:
        logger.exception("post_holding: reconcile failed for last4=%s (non-fatal)", last4)
        return None
    recovered = counts.get("inserted", 0) + counts.get("merged", 0) + counts.get("duplicate", 0)
    return recovered or None


@router.post("", response_model=HoldingRead, status_code=201)
async def post_holding(body: HoldingCreate, db: DB, person_id: PersonID):
    holding_type = validate_holding_type(body.holding_type)
    metadata = dict(body.metadata or {})
    if body.holding_type == "gold" and metal_quantity_grams(metadata) > 0 and not metadata.get("purchases"):
        try:
            g = metal_quantity_grams(metadata)
            iv = Decimal(str(metadata.get("invested_value") or 0))
            if g > 0:
                p_date_raw = metadata.pop("purchase_date", None)
                p_date = date.fromisoformat(str(p_date_raw)) if p_date_raw else date.today()
                eff_rate = (iv / g).quantize(Decimal("0.01")) if iv > 0 else Decimal(0)
                metadata["purchases"] = [{
                    "date": p_date.isoformat(),
                    "grams": float(g),
                    "total_cost_inr": float(iv.quantize(Decimal("0.01"))),
                    "rate_per_gram": float(eff_rate),
                    "pre_tax_rate_per_gram": None,
                    "invoice_no": None,
                    "order_id": None,
                    "source": "manual",
                }]
        except Exception:
            logger.debug("post_holding: could not seed initial gold purchase lot", exc_info=True)

    h = await create_holding(
        db,
        person_id=person_id,
        holding_type=holding_type,
        nickname=body.nickname,
        institution=body.institution,
        currency=body.currency,
        is_asset=default_is_asset(holding_type) if holding_type != "other" else body.is_asset,
        metadata=metadata,
    )
    if h.holding_type == "gold" and metal_quantity_grams(h.metadata_) > 0:
        try:
            await apply_auto_valuation(db, h)
            await db.commit()
        except Exception:
            logger.warning("post_holding: gold auto-valuation skipped", exc_info=True)
    elif h.holding_type == "nps" and h.metadata_.get("scheme_code") and (h.metadata_.get("units") or h.metadata_.get("quantity")):
        try:
            await apply_nps_auto_valuation(db, h)
            await db.commit()
        except Exception:
            logger.debug("post_holding: nps auto-valuation skipped", exc_info=True)
    elif should_reprice_holding(h):
        try:
            await price_holding(db, h)
        except Exception:
            logger.debug("post_holding: manual live price skipped", exc_info=True)
    reconciled = await _try_reconcile(db, person_id, body.metadata)
    read = (await _with_balances(db, [h]))[0]
    if reconciled:
        read.reconciled = reconciled
    return read


@router.patch("/{holding_id}", response_model=HoldingRead)
async def patch_holding(holding_id: UUID, body: HoldingUpdate, db: DB, person_id: PersonID):
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    h = await update_holding(
        db, h,
        nickname=body.nickname,
        institution=body.institution,
        is_active=body.is_active,
        metadata=body.metadata,
    )
    if h.holding_type == "gold" and metal_quantity_grams(h.metadata_) > 0:
        try:
            await apply_auto_valuation(db, h)
            await db.commit()
        except Exception:
            logger.warning("patch_holding: gold auto-valuation skipped", exc_info=True)
    elif h.holding_type == "nps" and h.metadata_.get("scheme_code") and (h.metadata_.get("units") or h.metadata_.get("quantity")):
        try:
            await apply_nps_auto_valuation(db, h)
            await db.commit()
        except Exception:
            logger.debug("patch_holding: nps auto-valuation skipped", exc_info=True)
    return (await _with_balances(db, [h]))[0]


@router.delete("/{holding_id}", status_code=204)
async def delete_holding_by_id(holding_id: UUID, db: DB, person_id: PersonID):
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    try:
        await delete_holding(db, h)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/{holding_id}/valuations", response_model=HoldingRead)
async def post_holding_valuation(holding_id: UUID, body: HoldingValuationCreate, db: DB, person_id: PersonID):
    """Record a manual balance for a holding with no automatic ingest source (PPF, NPS, gold, ...)."""
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    await add_manual_valuation(db, holding_id, body.value, body.as_of_date)
    return (await _with_balances(db, [h]))[0]


@router.post("/{holding_id}/gold/add-purchase", response_model=HoldingRead)
async def post_gold_add_purchase(
    holding_id: UUID, body: MetalPurchaseCreate, db: DB, person_id: PersonID
):
    from sync.precious_metals_sync import add_metal_purchase

    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    if h.holding_type != "gold":
        raise HTTPException(status_code=400, detail="Only gold/silver holdings support add-purchase")
    try:
        await add_metal_purchase(
            db,
            h,
            Decimal(str(body.grams)),
            Decimal(str(body.total_cost_inr)),
            purchase_date=body.purchase_date,
            source="manual",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return (await _with_balances(db, [h]))[0]


@router.post("/{holding_id}/valuations/auto", response_model=HoldingRead)
async def post_holding_valuation_auto(holding_id: UUID, db: DB, person_id: PersonID):
    """
    Gold/Silver or NPS: fetch live upstream rate (Groww/bullion feed or npsnav.in)
    and write a valuation snapshot.
    """
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")

    if h.holding_type == "gold":
        if metal_quantity_grams(h.metadata_) <= 0:
            raise HTTPException(status_code=400, detail="Set a quantity (grams) on this holding first")
        try:
            await apply_auto_valuation(db, h)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise HTTPException(status_code=502, detail=f"Couldn't reach the metal price service: {e}")
        await db.commit()
        return (await _with_balances(db, [h]))[0]

    if h.holding_type == "nps":
        if not h.metadata_.get("scheme_code") or not (h.metadata_.get("units") or h.metadata_.get("quantity")):
            raise HTTPException(status_code=400, detail="Set scheme_code and units on this NPS holding first")
        try:
            await apply_nps_auto_valuation(db, h)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise HTTPException(status_code=502, detail=f"Couldn't reach npsnav.in: {e}")
        await db.commit()
        return (await _with_balances(db, [h]))[0]

    raise HTTPException(status_code=400, detail="Auto-pricing is only available for gold/silver and NPS holdings")
