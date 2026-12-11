from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from api.core.deps import DB, PersonID
from api.models.counterparties import Counterparty
from api.schemas.counterparties import CounterpartyCreate, CounterpartyRead, CounterpartyUpdate
from api.services.counterparty import per_counterparty_balances

router = APIRouter()


@router.get("", response_model=list[CounterpartyRead])
async def list_counterparties(db: DB, person_id: PersonID):
    """Every counterparty with their derived balances (owed to you / held by you)."""
    rows = await per_counterparty_balances(db, person_id)
    return [CounterpartyRead(**r) for r in rows]


async def _owned(db, counterparty_id: UUID, person_id: UUID) -> Counterparty:
    cp = (
        await db.execute(
            select(Counterparty).where(
                Counterparty.id == counterparty_id, Counterparty.person_id == person_id
            )
        )
    ).scalar_one_or_none()
    if cp is None:
        raise HTTPException(status_code=404, detail="Counterparty not found")
    return cp


@router.post("", response_model=CounterpartyRead, status_code=201)
async def create_counterparty(body: CounterpartyCreate, db: DB, person_id: PersonID):
    existing = (
        await db.execute(
            select(Counterparty).where(
                Counterparty.person_id == person_id,
                func.lower(Counterparty.name) == body.name.lower(),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="A counterparty with that name already exists")

    cp = Counterparty(person_id=person_id, name=body.name, relationship=body.relationship)
    db.add(cp)
    await db.commit()
    await db.refresh(cp)
    return CounterpartyRead(id=cp.id, name=cp.name, relationship=cp.relationship)


@router.patch("/{counterparty_id}", response_model=CounterpartyRead)
async def update_counterparty(
    counterparty_id: UUID, body: CounterpartyUpdate, db: DB, person_id: PersonID
):
    cp = await _owned(db, counterparty_id, person_id)
    if body.name is not None and body.name.lower() != cp.name.lower():
        # (person_id, name) is UNIQUE — renaming onto an existing name used to
        # raise an IntegrityError → 500. Return the same 409 create() does.
        clash = (
            await db.execute(
                select(Counterparty).where(
                    Counterparty.person_id == person_id,
                    func.lower(Counterparty.name) == body.name.lower(),
                    Counterparty.id != cp.id,
                )
            )
        ).scalar_one_or_none()
        if clash is not None:
            raise HTTPException(status_code=409, detail="A counterparty with that name already exists")
        cp.name = body.name
    if body.relationship is not None:
        cp.relationship = body.relationship
    await db.commit()
    await db.refresh(cp)
    return CounterpartyRead(id=cp.id, name=cp.name, relationship=cp.relationship)


@router.delete("/{counterparty_id}", status_code=204)
async def delete_counterparty(counterparty_id: UUID, db: DB, person_id: PersonID):
    """Delete a counterparty. Existing transactions keep their nature but lose the
    link (FK ON DELETE SET NULL), so their amounts still stay out of spend/income."""
    cp = await _owned(db, counterparty_id, person_id)
    await db.delete(cp)
    await db.commit()
