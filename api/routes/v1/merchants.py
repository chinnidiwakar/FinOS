from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select, update

from api.core.deps import DB, PersonID
from api.models.transactions import Merchant, Transaction
from api.schemas.merchants import (
    MerchantApplied,
    MerchantCreate,
    MerchantMatches,
    MerchantRead,
    MerchantSelection,
    MerchantUpdate,
)
from api.schemas.transactions import TransactionRead
from api.services.merchant_matching import attach, historical_matches, normalize_name

router = APIRouter()


def _visible(person_id):
    return or_(Merchant.person_id == person_id, Merchant.person_id.is_(None))


@router.get("", response_model=list[MerchantRead])
async def list_merchants(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(Merchant).where(_visible(person_id)).order_by(Merchant.canonical_name)
        )
    ).scalars().all()
    return list(rows)


@router.post("", response_model=MerchantRead, status_code=201)
async def create_merchant(body: MerchantCreate, db: DB, person_id: PersonID):
    name = body.canonical_name.strip()
    existing = (
        await db.execute(
            select(Merchant).where(
                Merchant.person_id == person_id,
                func.lower(Merchant.canonical_name) == name.lower(),
            )
        )
    ).scalar_one_or_none()
    if existing:
        return existing
    row = Merchant(
        id=uuid4(),
        person_id=person_id,
        canonical_name=name,
        default_category=body.default_category,
        default_subcategory=body.default_subcategory,
        aliases=body.aliases,
        logo_url=body.logo_url,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _owned_merchant(db, merchant_id: UUID, person_id) -> Merchant:
    row = (await db.execute(select(Merchant).where(Merchant.id == merchant_id))).scalar_one_or_none()
    if row is None or row.person_id != person_id:
        raise HTTPException(status_code=404, detail="Merchant not found")
    return row


@router.patch("/{merchant_id}", response_model=MerchantRead)
async def update_merchant(merchant_id: UUID, body: MerchantUpdate, db: DB, person_id: PersonID):
    row = await _owned_merchant(db, merchant_id, person_id)
    updates = body.model_dump(exclude_unset=True)
    previous = row.canonical_name
    for key, value in updates.items():
        setattr(row, key, value)
    if "canonical_name" in updates and normalize_name(previous) != normalize_name(row.canonical_name):
        aliases = list(row.aliases or [])
        if normalize_name(previous) not in {normalize_name(a) for a in aliases}:
            aliases.append(previous)
        row.aliases = aliases
    await db.commit()
    await db.refresh(row)
    return row


@router.get("/{merchant_id}/matches", response_model=MerchantMatches)
async def preview_matches(
    merchant_id: UUID,
    db: DB,
    person_id: PersonID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    merchant = await _owned_merchant(db, merchant_id, person_id)
    limit = limit if isinstance(limit, int) else 100
    offset = offset if isinstance(offset, int) else 0
    query = await historical_matches(db, person_id, merchant)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(
        query.order_by(Transaction.txn_date.desc(), Transaction.id).offset(offset).limit(limit)
    )).scalars().all()
    return MerchantMatches(
        items=[TransactionRead.model_validate(row) for row in rows],
        total=int(total or 0),
    )


@router.post("/{merchant_id}/apply", response_model=MerchantApplied)
async def apply_matches(
    merchant_id: UUID, body: MerchantSelection, db: DB, person_id: PersonID,
):
    merchant = await _owned_merchant(db, merchant_id, person_id)
    wanted = list(dict.fromkeys(body.ids))
    query = await historical_matches(db, person_id, merchant)
    rows = list((await db.execute(
        query.where(Transaction.id.in_(wanted)).with_for_update()
    )).scalars())
    if len(rows) != len(wanted):
        raise HTTPException(status_code=409, detail="Some selected transactions changed. Preview again.")
    for txn in rows:
        attach(txn, merchant)
    await db.commit()
    return MerchantApplied(updated=len(rows))


@router.delete("/{merchant_id}", status_code=204)
async def delete_merchant(merchant_id: UUID, db: DB, person_id: PersonID):
    row = await _owned_merchant(db, merchant_id, person_id)
    await db.execute(
        update(Transaction)
        .where(Transaction.person_id == person_id, Transaction.merchant_id == row.id)
        .values(merchant_id=None)
    )
    await db.delete(row)
    await db.commit()
