from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, text

from api.core.deps import DB, AdminPerson
from api.models.persons import Person
from api.repos.persons import list_persons
from api.schemas.persons import PersonRead

router = APIRouter()


class PersonUpdate(BaseModel):
    is_active: bool | None = None


@router.get("", response_model=list[PersonRead])
async def get_persons(_admin: AdminPerson, db: DB):
    """List all profiles. Admin only."""
    return await list_persons(db)


@router.patch("/{person_id}")
async def update_person(
    person_id: UUID,
    body: PersonUpdate,
    _admin: AdminPerson,
    db: DB,
):
    """
    Admin only: update a person's is_active flag (enable/disable account).
    Accepts: { "is_active": bool }
    """
    result = await db.execute(select(Person).where(Person.id == person_id))
    person = result.scalar_one_or_none()
    if not person:
        raise HTTPException(status_code=404, detail="Person not found")

    if body.is_active is not None:
        person.is_active = body.is_active

    await db.commit()
    return {
        "id":        str(person.id),
        "name":      person.name,
        "email":     person.email,
        "role":      person.role,
        "is_active": person.is_active,
    }


@router.delete("/{person_id}/data", status_code=200)
async def reset_person_data(
    person_id: UUID,
    _admin: AdminPerson,
    db: DB,
    confirm: bool = Query(False),
):
    """
    Delete ALL financial data for a person (transactions, holdings, valuations).
    The person profile itself is kept. Admin only. Requires ?confirm=true.
    """
    result = await db.execute(select(Person).where(Person.id == person_id))
    person = result.scalar_one_or_none()
    if person is None:
        raise HTTPException(status_code=404, detail="Person not found")
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="Pass ?confirm=true to confirm deletion of all data for this person",
        )

    pid = str(person_id)
    deleted: dict[str, int] = {}

    for label, sql in [
        ("transaction_splits", """
            DELETE FROM transaction_splits
            WHERE transaction_id IN (
                SELECT id FROM transactions WHERE person_id = :pid
            )
        """),
        ("holding_flows", """
            DELETE FROM holding_flows
            WHERE holding_id IN (
                SELECT id FROM holdings WHERE person_id = :pid
            )
        """),
        ("holding_valuations", """
            DELETE FROM holding_valuations
            WHERE holding_id IN (
                SELECT id FROM holdings WHERE person_id = :pid
            )
        """),
        ("transactions",   "DELETE FROM transactions   WHERE person_id = :pid"),
        ("holdings",       "DELETE FROM holdings       WHERE person_id = :pid"),
    ]:
        r = await db.execute(text(sql), {"pid": pid})
        deleted[label] = r.rowcount

    await db.commit()
    return {"person_id": pid, "person_name": person.name, "deleted": deleted}
