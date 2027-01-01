from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.bill_occurrences import PaycheckSchedule
from api.repos.holdings import get_holding
from api.schemas.paychecks import PaycheckCreate, PaycheckRead, PaycheckUpdate
from api.services.bill_occurrences import VALID_CADENCES

router = APIRouter()


def _to_read(row: PaycheckSchedule) -> PaycheckRead:
    return PaycheckRead(
        id=row.id,
        label=row.label,
        amount=row.amount,
        cadence=row.cadence,
        next_date=row.next_date,
        account_id=row.account_id,
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("", response_model=list[PaycheckRead])
async def list_paychecks(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(PaycheckSchedule)
            .where(PaycheckSchedule.person_id == person_id, PaycheckSchedule.is_active.is_(True))
            .order_by(PaycheckSchedule.next_date, PaycheckSchedule.label)
        )
    ).scalars().all()
    return [_to_read(r) for r in rows]


@router.post("", response_model=PaycheckRead, status_code=201)
async def create_paycheck(body: PaycheckCreate, db: DB, person_id: PersonID):
    if body.cadence not in VALID_CADENCES:
        raise HTTPException(status_code=422, detail="cadence must be monthly, biweekly or weekly")
    if body.account_id is not None:
        holding = await get_holding(db, body.account_id, person_id)
        if holding is None:
            raise HTTPException(status_code=404, detail="Holding not found")
    row = PaycheckSchedule(
        id=uuid4(),
        person_id=person_id,
        label=body.label.strip(),
        amount=body.amount,
        cadence=body.cadence,
        next_date=body.next_date,
        account_id=body.account_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_read(row)


@router.patch("/{paycheck_id}", response_model=PaycheckRead)
async def update_paycheck(paycheck_id: UUID, body: PaycheckUpdate, db: DB, person_id: PersonID):
    row = (
        await db.execute(
            select(PaycheckSchedule).where(
                PaycheckSchedule.id == paycheck_id,
                PaycheckSchedule.person_id == person_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Paycheck schedule not found")
    fields = body.model_fields_set
    if "cadence" in fields and body.cadence is not None and body.cadence not in VALID_CADENCES:
        raise HTTPException(status_code=422, detail="cadence must be monthly, biweekly or weekly")
    if "account_id" in fields and body.account_id is not None:
        holding = await get_holding(db, body.account_id, person_id)
        if holding is None:
            raise HTTPException(status_code=404, detail="Holding not found")
    if body.label is not None and "label" in fields:
        row.label = body.label.strip()
    if body.amount is not None and "amount" in fields:
        row.amount = body.amount
    if body.cadence is not None and "cadence" in fields:
        row.cadence = body.cadence
    if body.next_date is not None and "next_date" in fields:
        row.next_date = body.next_date
    if "account_id" in fields:
        row.account_id = body.account_id
    if body.is_active is not None and "is_active" in fields:
        row.is_active = body.is_active
    await db.commit()
    await db.refresh(row)
    return _to_read(row)


@router.delete("/{paycheck_id}", status_code=204)
async def delete_paycheck(paycheck_id: UUID, db: DB, person_id: PersonID):
    row = (
        await db.execute(
            select(PaycheckSchedule).where(
                PaycheckSchedule.id == paycheck_id,
                PaycheckSchedule.person_id == person_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Paycheck schedule not found")
    await db.delete(row)
    await db.commit()
    return None
