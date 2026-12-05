"""
Statement upload endpoint.
Parses the uploaded file in-process and ingests directly — bypassing the Redis
queue. This is intentional for v1 (interactive upload via browser); the parser
worker + queue path is for automated/background ingestion.
"""

import logging
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, UploadFile

from api.core.deps import DB, PersonID
from api.repos.holdings import get_holding
from api.schemas.transactions import UploadResult
from api.services.statement_ingest import ingest_statement_file

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024   # 20 MB
ALLOWED_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".txt"}

router = APIRouter()


@router.post("/upload", response_model=UploadResult)
async def upload_statement(
    file: UploadFile,
    holding_id: UUID,
    db: DB,
    person_id: PersonID,
    password: str | None = Form(default=None),
):
    holding = await get_holding(db, holding_id, person_id)
    if holding is None:
        raise HTTPException(status_code=404, detail="Holding not found")

    # Validate extension
    suffix = Path(file.filename or "file").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail=f"File type '{suffix}' not supported. Allowed: {ALLOWED_EXTENSIONS}")

    # Read with size limit
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        # Detect parser name for the response before delegating
        from api.services.parser_registry import find_parser
        parser = find_parser(tmp_path, password=password or None, holding_type=holding.holding_type)
        if parser is None:
            other = find_parser(tmp_path, password=password or None)
            if other is not None and other.account_type and other.account_type != holding.holding_type:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"'{file.filename}' is a {other.account_type.replace('_', ' ')} statement, "
                        f"but you selected '{holding.nickname}' ({holding.holding_type.replace('_', ' ')})."
                    ),
                )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"No parser matched '{file.filename}'. Supported: Axis PDF/CSV, "
                    "HDFC Savings TXT (Delimited or Text), Axis CC XLSX, HDFC CC CSV, SBI PDF, "
                    "UCO/Kotak/IDBI PDF."
                ),
            )
        parser_name = type(parser).__name__
        parser_label = type(parser).display_label

        try:
            inserted, skipped = await ingest_statement_file(
                db, holding_id, person_id, tmp_path, password=password or None
            )
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    finally:
        try:
            tmp_path.unlink()
        except Exception as e:
            logger.warning("Failed to delete temp file %s: %s", tmp_path, e)

    return UploadResult(
        filename=file.filename or "",
        parser=parser_name,
        parser_label=parser_label,
        inserted=inserted,
        skipped=skipped,
    )
