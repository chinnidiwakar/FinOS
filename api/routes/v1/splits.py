"""Transaction splits (#4 from sure — uses existing transaction_splits table)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, select

from api.core.deps import DB, PersonID
from api.models.transactions import Transaction, TransactionSplit

router = APIRouter()


class SplitItemInput(BaseModel):
    amount: Decimal = Field(gt=0)
    category: str = Field(min_length=1, max_length=100)
    subcategory: str | None = None
    notes: str | None = None


class SplitItemRead(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    transaction_id: UUID
    amount: Decimal
    category: str
    subcategory: str | None
    notes: str | None


class ReplaceSplitsRequest(BaseModel):
    splits: list[SplitItemInput] = Field(min_length=2)


@router.get("/{txn_id}/splits", response_model=list[SplitItemRead])
async def get_splits(txn_id: UUID, db: DB, person_id: PersonID):
    txn = (
        await db.execute(select(Transaction.id).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    rows = (
        await db.execute(
            select(TransactionSplit)
            .where(TransactionSplit.transaction_id == txn_id)
            .order_by(TransactionSplit.created_at.asc())
        )
    ).scalars().all()
    return [SplitItemRead.model_validate(r) for r in rows]


@router.put("/{txn_id}/splits", response_model=list[SplitItemRead])
async def replace_splits(txn_id: UUID, body: ReplaceSplitsRequest, db: DB, person_id: PersonID):
    txn = (
        await db.execute(select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")

    target = abs(Decimal(str(txn.amount)))
    total = sum((Decimal(str(s.amount)) for s in body.splits), Decimal("0"))
    if abs(total - target) > Decimal("0.01"):
        raise HTTPException(
            status_code=422,
            detail=f"Split amounts ({total:.2f}) must equal transaction amount ({target:.2f})",
        )

    await db.execute(sa_delete(TransactionSplit).where(TransactionSplit.transaction_id == txn_id))
    created: list[TransactionSplit] = []
    for s in body.splits:
        row = TransactionSplit(
            id=uuid4(),
            transaction_id=txn_id,
            amount=s.amount,
            category=s.category.strip(),
            subcategory=s.subcategory.strip() if s.subcategory else None,
            notes=s.notes,
        )
        db.add(row)
        created.append(row)
    await db.commit()
    for r in created:
        await db.refresh(r)
    return [SplitItemRead.model_validate(r) for r in created]


@router.delete("/{txn_id}/splits", status_code=204)
async def clear_splits(txn_id: UUID, db: DB, person_id: PersonID):
    txn = (
        await db.execute(select(Transaction.id).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    await db.execute(sa_delete(TransactionSplit).where(TransactionSplit.transaction_id == txn_id))
    await db.commit()
