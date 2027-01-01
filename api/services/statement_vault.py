"""Statement Vault — private storage and lifecycle for statement files."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.config import settings
from api.models.statement_vault import StatementDocument

ALLOWED_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".txt"}
MAX_STATEMENT_BYTES = 20 * 1024 * 1024  # 20 MB
STATUSES = {"parsed", "needs_account", "needs_review", "unsupported", "failed"}
_OUTCOME_FIELDS = {
    "status", "parser_name", "parser_label", "inserted", "skipped",
    "statement_period", "error", "holding_id",
}

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def safe_filename(filename: str | None) -> str:
    raw = Path(filename or "statement").name
    ext = Path(raw).suffix.lower() or ".dat"
    stem = _SAFE_NAME_RE.sub("_", Path(raw).stem).strip("._") or "statement"
    return f"{stem[:100]}{ext}"


def resolve_statement_path(storage_path: str) -> Path:
    base = Path(settings.documents_dir).resolve()
    target = Path(storage_path).resolve()
    if not target.is_relative_to(base):
        raise HTTPException(status_code=403, detail="Invalid document storage reference")
    return target


def statement_content_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return {
        ".pdf": "application/pdf",
        ".csv": "text/csv",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".txt": "text/plain",
    }.get(ext, "application/octet-stream")


async def store_statement_document(
    db: AsyncSession,
    person_id: UUID,
    filename: str | None,
    content: bytes,
    *,
    source: str = "upload",
    holding_id: UUID | None = None,
    source_ref: str | None = None,
    content_type: str | None = None,
) -> tuple[StatementDocument, bool]:
    """Persist a statement file (SHA-256 dedup per person).

    Returns (document, created). Duplicate content returns the existing row
    and does not write a second file.
    """
    if len(content) > MAX_STATEMENT_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    digest = hashlib.sha256(content).hexdigest()
    existing = (
        await db.execute(
            select(StatementDocument).where(
                StatementDocument.person_id == person_id,
                StatementDocument.sha256 == digest,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if holding_id is not None and existing.holding_id is None:
            existing.holding_id = holding_id
            await db.commit()
            await db.refresh(existing)
        return existing, False

    doc_id = uuid.uuid4()
    display_name = Path(filename or "statement.pdf").name[:255]
    base = Path(settings.documents_dir).resolve()
    dest_dir = (base / "statements" / str(person_id)).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / f"{doc_id}_{safe_filename(display_name)}").resolve()
    if not dest_path.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Invalid file path")
    dest_path.write_bytes(content)

    doc = StatementDocument(
        id=doc_id,
        person_id=person_id,
        holding_id=holding_id,
        source=source,
        filename=display_name,
        content_type=content_type,
        file_size=len(content),
        sha256=digest,
        storage_path=str(dest_path),
        status="unsupported",
        source_ref=source_ref,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return doc, True


async def update_document_outcome(db: AsyncSession, doc: StatementDocument, **fields) -> StatementDocument:
    unknown = set(fields) - _OUTCOME_FIELDS
    if unknown:
        raise ValueError(f"Unknown statement document fields: {sorted(unknown)}")
    for key, value in fields.items():
        if key == "status" and value not in STATUSES:
            raise ValueError(f"Invalid statement document status: {value!r}")
        setattr(doc, key, value)
    await db.commit()
    await db.refresh(doc)
    return doc


async def get_document_for_person(
    db: AsyncSession, person_id: UUID, doc_id: UUID
) -> StatementDocument | None:
    return (
        await db.execute(
            select(StatementDocument).where(
                StatementDocument.id == doc_id,
                StatementDocument.person_id == person_id,
            )
        )
    ).scalar_one_or_none()


async def list_documents(
    db: AsyncSession,
    person_id: UUID,
    *,
    status: str | None = None,
    holding_id: UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[StatementDocument]:
    query = select(StatementDocument).where(StatementDocument.person_id == person_id)
    if status:
        query = query.where(StatementDocument.status == status)
    if holding_id:
        query = query.where(StatementDocument.holding_id == holding_id)
    query = (
        query.order_by(StatementDocument.created_at.desc(), StatementDocument.id)
        .offset(offset)
        .limit(limit)
    )
    return list((await db.execute(query)).scalars())


def document_bytes(doc: StatementDocument) -> bytes:
    path = resolve_statement_path(doc.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file missing from storage")
    return path.read_bytes()


async def delete_document(db: AsyncSession, doc: StatementDocument) -> None:
    try:
        path = resolve_statement_path(doc.storage_path)
        path.unlink(missing_ok=True)
    except HTTPException:
        pass
    await db.delete(doc)
    await db.commit()
