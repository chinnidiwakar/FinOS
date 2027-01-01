"""Tags & transaction tagging (#3 from sure)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, func, select

from api.core.deps import DB, PersonID
from api.models.planning import Tag, TransactionTag
from api.models.transactions import Transaction

router = APIRouter()


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    color: str | None = Field(default=None, max_length=20)


class TagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    color: str | None = Field(default=None, max_length=20)


class TagRead(BaseModel):
    id: UUID
    name: str
    color: str | None
    txn_count: int = 0
    created_at: datetime


class SetTransactionTagsRequest(BaseModel):
    tag_ids: list[UUID] = Field(default_factory=list)


@router.get("", response_model=list[TagRead])
async def list_tags(db: DB, person_id: PersonID):
    tags = (
        await db.execute(select(Tag).where(Tag.person_id == person_id).order_by(Tag.name.asc()))
    ).scalars().all()
    if not tags:
        return []
    counts_rows = (
        await db.execute(
            select(TransactionTag.tag_id, func.count().label("cnt"))
            .where(TransactionTag.tag_id.in_([t.id for t in tags]))
            .group_by(TransactionTag.tag_id)
        )
    ).all()
    counts = {r.tag_id: r.cnt for r in counts_rows}
    return [
        TagRead(id=t.id, name=t.name, color=t.color, txn_count=counts.get(t.id, 0), created_at=t.created_at)
        for t in tags
    ]


@router.post("", response_model=TagRead, status_code=201)
async def create_tag(body: TagCreate, db: DB, person_id: PersonID):
    name = body.name.strip().lstrip("#")
    if not name:
        raise HTTPException(status_code=422, detail="Tag name cannot be empty")
    existing = (
        await db.execute(
            select(Tag).where(Tag.person_id == person_id, func.lower(Tag.name) == name.lower())
        )
    ).scalar_one_or_none()
    if existing:
        return TagRead(id=existing.id, name=existing.name, color=existing.color, txn_count=0, created_at=existing.created_at)
    tag = Tag(id=uuid4(), person_id=person_id, name=name, color=body.color)
    db.add(tag)
    await db.commit()
    await db.refresh(tag)
    return TagRead(id=tag.id, name=tag.name, color=tag.color, txn_count=0, created_at=tag.created_at)


@router.patch("/{tag_id}", response_model=TagRead)
async def update_tag(tag_id: UUID, body: TagUpdate, db: DB, person_id: PersonID):
    tag = (
        await db.execute(select(Tag).where(Tag.id == tag_id, Tag.person_id == person_id))
    ).scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    if body.name is not None:
        name = body.name.strip().lstrip("#")
        if not name:
            raise HTTPException(status_code=422, detail="Tag name cannot be empty")
        tag.name = name
    if body.color is not None:
        tag.color = body.color
    await db.commit()
    await db.refresh(tag)
    return TagRead(id=tag.id, name=tag.name, color=tag.color, txn_count=0, created_at=tag.created_at)


@router.delete("/{tag_id}", status_code=204)
async def delete_tag(tag_id: UUID, db: DB, person_id: PersonID):
    tag = (
        await db.execute(select(Tag).where(Tag.id == tag_id, Tag.person_id == person_id))
    ).scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    await db.delete(tag)
    await db.commit()


@router.get("/transactions/{txn_id}", response_model=list[TagRead])
async def get_transaction_tags(txn_id: UUID, db: DB, person_id: PersonID):
    txn = (
        await db.execute(select(Transaction.id).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    rows = (
        await db.execute(
            select(Tag)
            .join(TransactionTag, TransactionTag.tag_id == Tag.id)
            .where(TransactionTag.transaction_id == txn_id, Tag.person_id == person_id)
            .order_by(Tag.name.asc())
        )
    ).scalars().all()
    return [TagRead(id=t.id, name=t.name, color=t.color, txn_count=0, created_at=t.created_at) for t in rows]


@router.put("/transactions/{txn_id}", response_model=list[TagRead])
async def set_transaction_tags(txn_id: UUID, body: SetTransactionTagsRequest, db: DB, person_id: PersonID):
    txn = (
        await db.execute(select(Transaction.id).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    valid_tags = []
    if body.tag_ids:
        valid_tags = (
            await db.execute(
                select(Tag).where(Tag.person_id == person_id, Tag.id.in_(body.tag_ids))
            )
        ).scalars().all()
    await db.execute(sa_delete(TransactionTag).where(TransactionTag.transaction_id == txn_id))
    for t in valid_tags:
        db.add(TransactionTag(transaction_id=txn_id, tag_id=t.id))
    await db.commit()
    return [TagRead(id=t.id, name=t.name, color=t.color, txn_count=0, created_at=t.created_at) for t in valid_tags]
