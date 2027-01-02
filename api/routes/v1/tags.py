"""Tags & transaction tagging (#3 from sure)."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, func, select

from api.core.deps import DB, PersonID
from api.models.planning import Tag, TransactionTag
from api.models.transactions import Transaction

router = APIRouter()

_HEX_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_TOKEN_COLOR_RE = re.compile(r"^[a-z0-9_-]{1,20}$")


def normalize_tag_color(color: str | None) -> str | None:
    """Validate/normalise an optional tag color.

    Accepts `#RRGGBB` (stored lowercase with the leading #) or a short palette
    token like `"blue"`; anything else is rejected (422) rather than persisted.
    """
    if color is None:
        return None
    raw = color.strip()
    if not raw:
        return None
    if _HEX_COLOR_RE.match(raw):
        return ("#" + raw.lstrip("#").lower())
    if _TOKEN_COLOR_RE.match(raw):
        return raw.lower()
    raise HTTPException(status_code=422, detail="Color must be #RRGGBB or a short name")


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    color: str | None = Field(default=None, max_length=20)


class TagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    # Explicit null clears the color; omitted leaves it untouched.
    color: str | None = Field(default=None, max_length=20)


class TagRead(BaseModel):
    id: UUID
    name: str
    color: str | None
    txn_count: int = 0
    created_at: datetime


class SetTransactionTagsRequest(BaseModel):
    tag_ids: list[UUID] = Field(default_factory=list)


async def _counts_for(db, tag_ids: list[UUID]) -> dict[UUID, int]:
    if not tag_ids:
        return {}
    rows = (
        await db.execute(
            select(TransactionTag.tag_id, func.count().label("cnt"))
            .where(TransactionTag.tag_id.in_(tag_ids))
            .group_by(TransactionTag.tag_id)
        )
    ).all()
    return {r.tag_id: r.cnt for r in rows}


def _read(tag: Tag, counts: dict[UUID, int]) -> TagRead:
    return TagRead(
        id=tag.id,
        name=tag.name,
        color=tag.color,
        txn_count=counts.get(tag.id, 0),
        created_at=tag.created_at,
    )


@router.get("", response_model=list[TagRead])
async def list_tags(db: DB, person_id: PersonID):
    tags = (
        await db.execute(select(Tag).where(Tag.person_id == person_id).order_by(Tag.name.asc()))
    ).scalars().all()
    if not tags:
        return []
    counts = await _counts_for(db, [t.id for t in tags])
    return [_read(t, counts) for t in tags]


@router.post("", response_model=TagRead, status_code=201)
async def create_tag(body: TagCreate, db: DB, person_id: PersonID):
    name = body.name.strip().lstrip("#")
    if not name:
        raise HTTPException(status_code=422, detail="Tag name cannot be empty")
    color = normalize_tag_color(body.color)
    existing = (
        await db.execute(
            select(Tag).where(Tag.person_id == person_id, func.lower(Tag.name) == name.lower())
        )
    ).scalar_one_or_none()
    if existing:
        counts = await _counts_for(db, [existing.id])
        return _read(existing, counts)
    tag = Tag(id=uuid4(), person_id=person_id, name=name, color=color)
    db.add(tag)
    await db.commit()
    await db.refresh(tag)
    return _read(tag, {})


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
    if "color" in body.model_fields_set:
        tag.color = normalize_tag_color(body.color)
    await db.commit()
    await db.refresh(tag)
    counts = await _counts_for(db, [tag.id])
    return _read(tag, counts)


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
    counts = await _counts_for(db, [t.id for t in rows])
    return [_read(t, counts) for t in rows]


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
    counts = await _counts_for(db, [t.id for t in valid_tags])
    return [_read(t, counts) for t in valid_tags]
