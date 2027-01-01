from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.statement_vault import CsvImportProfile
from api.repos.holdings import get_holding
from api.schemas.statement_vault import CsvProfileCreate, CsvProfileRead
from api.services.csv_import import (
    commit_import,
    parse_import,
    preview_csv,
    suggest_mapping,
    validate_profile_mapping,
)

router = APIRouter()


class ParseImportRequest(BaseModel):
    csv_text: str
    mapping: dict
    date_format: str = "YYYY-MM-DD"
    amount_mode: str = "signed"


class CommitImportRequest(BaseModel):
    account_id: UUID
    rows: list[dict] = Field(min_length=1)


@router.post("/preview")
async def preview_import(
    person_id: PersonID,
    file: UploadFile = File(...),
    use_ai: bool = Query(default=False),
):
    raw_bytes = await file.read()
    try:
        raw = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV must be UTF-8 text") from exc
    if not raw.strip():
        raise HTTPException(status_code=422, detail="CSV file is empty")
    try:
        preview = preview_csv(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    preview.pop("headerless", None)
    if use_ai:
        preview = await suggest_mapping({**preview, "headerless": preview_csv(raw).get("headerless")})
        preview.pop("headerless", None)
    return preview


@router.post("/parse")
async def parse_import_rows(body: ParseImportRequest, person_id: PersonID):
    try:
        return parse_import(body.csv_text, body.mapping, body.date_format, body.amount_mode)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/commit")
async def commit_import_rows(body: CommitImportRequest, db: DB, person_id: PersonID):
    holding = await get_holding(db, body.account_id, person_id)
    if holding is None:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        return await commit_import(db, person_id, body.account_id, body.rows)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _profile_read(row: CsvImportProfile) -> CsvProfileRead:
    return CsvProfileRead(
        id=row.id,
        name=row.name,
        mapping=row.mapping,
        date_format=row.date_format,
        amount_mode=row.amount_mode,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/profiles", response_model=list[CsvProfileRead])
async def list_csv_profiles(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(CsvImportProfile)
            .where(CsvImportProfile.person_id == person_id)
            .order_by(CsvImportProfile.name)
        )
    ).scalars().all()
    return [_profile_read(r) for r in rows]


@router.post("/profiles", response_model=CsvProfileRead, status_code=201)
async def save_csv_profile(body: CsvProfileCreate, db: DB, person_id: PersonID):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Profile name is required")
    try:
        validate_profile_mapping(body.mapping, body.date_format, body.amount_mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    existing = (
        await db.execute(
            select(CsvImportProfile).where(
                CsvImportProfile.person_id == person_id,
                CsvImportProfile.name == name,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.mapping = body.mapping
        existing.date_format = body.date_format
        existing.amount_mode = body.amount_mode
        await db.commit()
        await db.refresh(existing)
        return _profile_read(existing)
    row = CsvImportProfile(
        person_id=person_id,
        name=name,
        mapping=body.mapping,
        date_format=body.date_format,
        amount_mode=body.amount_mode,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _profile_read(row)


@router.delete("/profiles/{profile_id}", status_code=204)
async def delete_csv_profile(profile_id: UUID, db: DB, person_id: PersonID):
    row = (
        await db.execute(
            select(CsvImportProfile).where(
                CsvImportProfile.id == profile_id,
                CsvImportProfile.person_id == person_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    await db.delete(row)
    await db.commit()
    return None
