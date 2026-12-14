"""
Manual sync trigger routes.
Accepts raw MCP response bodies and calls the relevant sync service.
"""

import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Form, HTTPException, UploadFile
from pydantic import BaseModel

from api.core.deps import DB, PersonID
from parsers.hdfc_ppf_pdf import parse as parse_hdfc_ppf
from sync.groww_sync import sync_groww_portfolio
from sync.indmoney_sync import sync_indmoney_mf, sync_indmoney_nps, sync_indmoney_ppf, sync_indmoney_us_stocks
from sync.ppf_statement_sync import sync_ppf_statement

router = APIRouter()


class SyncResult(BaseModel):
    created: int
    updated: int
    skipped: int
    as_of: str
    total_invested: float
    total_current: float
    total_pnl: float


class PPFStatementSyncResult(BaseModel):
    created: int
    updated: int
    rows_synced: int
    as_of: str
    closing_balance: float


class GrowwSyncRequest(BaseModel):
    result: dict[str, Any]     # full get_equity_portfolio_holdings["result"]
    as_of: date | None = None


class IndMoneySyncRequest(BaseModel):
    holdings: list[dict[str, Any]]   # holdings array from networth_holdings result
    as_of: date | None = None


@router.post("/groww", response_model=SyncResult)
async def sync_groww(body: GrowwSyncRequest, db: DB, person_id: PersonID):
    """Sync Groww equity portfolio (stocks + ETFs)."""
    result = await sync_groww_portfolio(db, person_id, body.result, as_of=body.as_of)
    return SyncResult(**result)


@router.post("/indmoney-mf", response_model=SyncResult)
async def sync_mf(body: IndMoneySyncRequest, db: DB, person_id: PersonID):
    """Sync IndMoney mutual fund holdings."""
    result = await sync_indmoney_mf(db, person_id, body.holdings, as_of=body.as_of)
    return SyncResult(**result)


@router.post("/indmoney-us", response_model=SyncResult)
async def sync_us(body: IndMoneySyncRequest, db: DB, person_id: PersonID):
    """Sync IndMoney US stock holdings."""
    result = await sync_indmoney_us_stocks(db, person_id, body.holdings, as_of=body.as_of)
    return SyncResult(**result)


@router.post("/indmoney-nps", response_model=SyncResult)
async def sync_nps(body: IndMoneySyncRequest, db: DB, person_id: PersonID):
    """Sync IndMoney NPS holdings."""
    result = await sync_indmoney_nps(db, person_id, body.holdings, as_of=body.as_of)
    return SyncResult(**result)


@router.post("/indmoney-ppf", response_model=SyncResult)
async def sync_ppf(body: IndMoneySyncRequest, db: DB, person_id: PersonID):
    """Sync IndMoney PPF holdings."""
    result = await sync_indmoney_ppf(db, person_id, body.holdings, as_of=body.as_of)
    return SyncResult(**result)


@router.post("/ppf-statement", response_model=PPFStatementSyncResult)
async def sync_ppf_pdf(
    file: UploadFile,
    db: DB,
    person_id: PersonID,
    password: str | None = Form(default=None),
):
    """Parse an HDFC PPF statement PDF and backfill the matching `ppf` holding's balance history."""
    max_bytes = 20 * 1024 * 1024
    suffix = Path(file.filename or "ppf.pdf").suffix.lower() or ".pdf"
    if suffix != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF files are supported")
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        account_no, rows = parse_hdfc_ppf(tmp_path, password=password)
    finally:
        tmp_path.unlink(missing_ok=True)

    if not rows:
        raise HTTPException(status_code=422, detail="No PPF statement rows found — check password or file format")

    result = await sync_ppf_statement(db, person_id, account_no, rows)
    return PPFStatementSyncResult(**result)
