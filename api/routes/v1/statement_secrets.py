"""
Statement-secrets settings routes.

All responses return only "set / not-set" flags — never raw DOB or passwords.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.core.deps import DB, PersonID
from api.repos import statement_secrets as repo

router = APIRouter()


class DobRequest(BaseModel):
    dob: date


class HoldingOverrideRequest(BaseModel):
    name_on_card: str | None = None
    password: str | None = None


# ── Status ────────────────────────────────────────────────────────────────────

@router.get("/")
async def get_status(person_id: PersonID, db: DB):
    """Return set/not-set flags — never raw values."""
    return await repo.has_any_secrets(db, person_id)


# ── DOB ───────────────────────────────────────────────────────────────────────

@router.put("/dob", status_code=204)
async def set_dob(body: DobRequest, person_id: PersonID, db: DB):
    """Store encrypted DOB for password derivation."""
    await repo.set_dob(db, person_id, body.dob)
    await db.commit()


@router.delete("/dob", status_code=204)
async def clear_dob(person_id: PersonID, db: DB):
    """Remove stored DOB."""
    row = await repo._get_row(db, person_id)
    if row is not None:
        row.dob_enc = None
        await db.commit()


# ── Per-holding overrides ─────────────────────────────────────────────────────

@router.get("/holdings/{holding_id}")
async def get_override_status(holding_id: UUID, person_id: PersonID, db: DB):
    """Return which override fields are set for a holding — never raw values."""
    override = await repo.get_override(db, person_id, holding_id)
    return {
        "name_on_card_set": bool(override.get("name_on_card")),
        "password_set":     bool(override.get("password")),
    }


@router.put("/holdings/{holding_id}", status_code=204)
async def set_override(
    holding_id: UUID,
    body: HoldingOverrideRequest,
    person_id: PersonID,
    db: DB,
):
    """
    Set name-on-card and/or explicit password override for a holding.
    Only the fields actually present in the request are touched — omitted fields
    keep their current value; an explicit null clears that field.
    """
    provided = body.model_fields_set
    if not provided:
        raise HTTPException(status_code=400, detail="Provide name_on_card or password")
    updates: dict = {}
    if "name_on_card" in provided:
        updates["name_on_card"] = body.name_on_card
    if "password" in provided:
        updates["password"] = body.password
    await repo.set_override(db, person_id, holding_id, **updates)
    await db.commit()


@router.delete("/holdings/{holding_id}", status_code=204)
async def clear_override(holding_id: UUID, person_id: PersonID, db: DB):
    """Remove all overrides for a holding."""
    await repo.clear_override(db, person_id, holding_id)
    await db.commit()
