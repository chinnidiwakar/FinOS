"""Repo for the cached daily bills-digest sentence (one row per person)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bill_digest import BillDigest


async def get_today(db: AsyncSession, person_id: UUID, today: date) -> str | None:
    """Return today's cached digest text, or None if absent/stale."""
    res = await db.execute(
        select(BillDigest).where(BillDigest.person_id == person_id, BillDigest.digest_date == today)
    )
    row = res.scalar_one_or_none()
    return row.text if row else None


async def set_today(db: AsyncSession, person_id: UUID, today: date, text: str) -> None:
    stmt = (
        pg_insert(BillDigest)
        .values(person_id=person_id, digest_date=today, text=text)
        .on_conflict_do_update(
            index_elements=[BillDigest.person_id],
            set_={"digest_date": today, "text": text},
        )
    )
    await db.execute(stmt)
