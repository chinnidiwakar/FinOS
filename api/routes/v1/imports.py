from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from api.core.deps import DB, PersonID
from api.repos.holdings import get_holding
from api.services.csv_import import commit_import, parse_import, preview_csv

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
async def preview_import(person_id: PersonID, file: UploadFile = File(...)):
    raw = (await file.read()).decode("utf-8-sig")
    if not raw.strip():
        raise HTTPException(status_code=422, detail="CSV file is empty")
    return preview_csv(raw)


@router.post("/parse")
async def parse_import_rows(body: ParseImportRequest, person_id: PersonID):
    try:
        return parse_import(body.csv_text, body.mapping, body.date_format, body.amount_mode)
    except ValueError as exc:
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
