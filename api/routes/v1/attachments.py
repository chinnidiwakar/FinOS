"""Transaction receipt/invoice attachments (#5 from sure — reuses DOCUMENTS_DIR)."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.models.planning import TransactionAttachment
from api.models.transactions import Transaction

router = APIRouter()

_MAX_BYTES = 15 * 1024 * 1024  # 15 MB
_ALLOWED_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"}


class AttachmentRead(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    transaction_id: UUID
    filename: str
    content_type: str
    file_size: int
    created_at: datetime


def _safe_base_dir(person_id: UUID) -> Path:
    base = Path(settings.documents_dir).resolve() / "txn_attachments" / str(person_id)
    base.mkdir(parents=True, exist_ok=True)
    return base


@router.get("/{txn_id}/attachments", response_model=list[AttachmentRead])
async def list_attachments(txn_id: UUID, db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(TransactionAttachment)
            .where(
                TransactionAttachment.transaction_id == txn_id,
                TransactionAttachment.person_id == person_id,
            )
            .order_by(TransactionAttachment.created_at.desc())
        )
    ).scalars().all()
    return [AttachmentRead.model_validate(r) for r in rows]


@router.post("/{txn_id}/attachments", response_model=AttachmentRead, status_code=201)
async def upload_attachment(
    txn_id: UUID,
    db: DB,
    person_id: PersonID,
    file: UploadFile = File(...),
):
    txn = (
        await db.execute(select(Transaction.id).where(Transaction.id == txn_id, Transaction.person_id == person_id))
    ).scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")

    orig_name = os.path.basename(file.filename or "receipt")
    ext = Path(orig_name).suffix.lower()
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(status_code=422, detail=f"Unsupported file type {ext!r}. Allowed: PDF, PNG, JPG, WEBP, TXT")

    data = await file.read()
    if len(data) > _MAX_BYTES:
        raise HTTPException(status_code=413, detail="Attachment exceeds 15 MB limit")

    att_id = uuid4()
    dest = _safe_base_dir(person_id) / f"{att_id}{ext}"
    dest.write_bytes(data)

    att = TransactionAttachment(
        id=att_id,
        person_id=person_id,
        transaction_id=txn_id,
        filename=orig_name[:255],
        content_type=file.content_type or "application/octet-stream",
        file_size=len(data),
        storage_path=str(dest),
    )
    db.add(att)
    await db.commit()
    await db.refresh(att)
    return AttachmentRead.model_validate(att)


@router.get("/{txn_id}/attachments/{att_id}/download")
async def download_attachment(txn_id: UUID, att_id: UUID, db: DB, person_id: PersonID):
    att = (
        await db.execute(
            select(TransactionAttachment).where(
                TransactionAttachment.id == att_id,
                TransactionAttachment.transaction_id == txn_id,
                TransactionAttachment.person_id == person_id,
            )
        )
    ).scalar_one_or_none()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    base = Path(settings.documents_dir).resolve()
    target = Path(att.storage_path).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Attachment file missing")
    return FileResponse(target, media_type=att.content_type, filename=att.filename)


@router.delete("/{txn_id}/attachments/{att_id}", status_code=204)
async def delete_attachment(txn_id: UUID, att_id: UUID, db: DB, person_id: PersonID):
    att = (
        await db.execute(
            select(TransactionAttachment).where(
                TransactionAttachment.id == att_id,
                TransactionAttachment.transaction_id == txn_id,
                TransactionAttachment.person_id == person_id,
            )
        )
    ).scalar_one_or_none()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    try:
        base = Path(settings.documents_dir).resolve()
        target = Path(att.storage_path).resolve()
        if str(target).startswith(str(base)) and target.is_file():
            target.unlink()
    except Exception:
        pass
    await db.delete(att)
    await db.commit()
