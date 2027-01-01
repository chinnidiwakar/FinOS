from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, or_, select

from api.core.deps import DB, PersonID
from api.models.transactions import Merchant
from api.schemas.merchants import MerchantCreate, MerchantRead, MerchantUpdate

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
    for key, value in updates.items():
        setattr(row, key, value)
    await db.commit()
    await db.refresh(row)
    return row


@router.delete("/{merchant_id}", status_code=204)
async def delete_merchant(merchant_id: UUID, db: DB, person_id: PersonID):
    row = await _owned_merchant(db, merchant_id, person_id)
    await db.delete(row)
    await db.commit()
