import logging

import httpx
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.repos import connections as connections_repo
from api.repos.holdings import (
    add_manual_valuation, create_holding, delete_holding, get_holding, get_latest_valuations,
    holding_to_read, list_holdings, update_holding,
)
from api.schemas.holdings import HoldingCreate, HoldingRead, HoldingUpdate, HoldingValuationCreate
from api.services.email_ingest import build_client_for_connection, reconcile_unresolved
from api.services.gold_price import apply_auto_valuation, fetch_india_24k_price_per_gram

logger = logging.getLogger(__name__)
router = APIRouter()


async def _with_balances(session, holdings: list[Holding]) -> list[HoldingRead]:
    snapshots = await get_latest_valuations(session, [h.id for h in holdings])
    return [holding_to_read(h, snapshots.get(h.id)) for h in holdings]


@router.get("", response_model=list[HoldingRead])
async def get_holdings(
    db: DB,
    person_id: PersonID,
    accounts_only: bool = Query(default=False, description="Exclude investment holdings (stocks, MFs)"),
):
    return await _with_balances(
        db, await list_holdings(db, person_id, only_accounts=accounts_only)
    )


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
        counts = await reconcile_unresolved(db, gmail_client, person_id, last4=last4)
    except Exception:
        logger.exception("post_holding: reconcile failed for last4=%s (non-fatal)", last4)
        return None
    recovered = counts.get("inserted", 0) + counts.get("merged", 0) + counts.get("duplicate", 0)
    return recovered or None


@router.post("", response_model=HoldingRead, status_code=201)
async def post_holding(body: HoldingCreate, db: DB, person_id: PersonID):
    h = await create_holding(
        db,
        person_id=person_id,
        holding_type=body.holding_type,
        nickname=body.nickname,
        institution=body.institution,
        currency=body.currency,
        is_asset=body.is_asset,
        metadata=body.metadata,
    )
    reconciled = await _try_reconcile(db, person_id, body.metadata)
    return holding_to_read(h, reconciled=reconciled)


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


@router.post("/{holding_id}/valuations/auto", response_model=HoldingRead)
async def post_holding_valuation_auto(holding_id: UUID, db: DB, person_id: PersonID):
    """
    Gold only: fetch today's India 24K gold rate (Groww feed) and write a
    purity-adjusted valuation (quantity_grams x price/gram), source="gold_price_api".
    """
    h = await get_holding(db, holding_id, person_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    if h.holding_type != "gold":
        raise HTTPException(status_code=400, detail="Auto-pricing is only available for gold holdings")
    if not h.metadata_.get("quantity_grams"):
        raise HTTPException(status_code=400, detail="Set a quantity (grams) on this holding first")
    try:
        price_24k = await fetch_india_24k_price_per_gram()
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise HTTPException(status_code=502, detail=f"Couldn't reach the gold price service: {e}")
    await apply_auto_valuation(db, h, price_24k)
    return (await _with_balances(db, [h]))[0]
