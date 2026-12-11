"""Private document storage and metadata management for insurance policies."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.config import settings
from api.models.audit import AuditEvent
from api.models.insurance import InsurancePolicy, PolicyDocument
from api.schemas.insurance import DOCUMENT_TYPES

ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024  # 20 MB

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def validate_document_upload(filename: str | None, size_bytes: int) -> tuple[str, str]:
    """Validate extension and size limit, returning (sanitized_name, extension)."""
    raw_name = Path(filename or "document.pdf").name
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_DOCUMENT_EXTENSIONS))}",
        )
    if size_bytes <= 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if size_bytes > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 20 MB limit")
    safe_name = _SAFE_NAME_RE.sub("_", raw_name).strip("._") or f"document{ext}"
    return safe_name[:120], ext


def resolve_private_document_path(storage_reference: str) -> Path:
    """Resolve storage_reference safely under settings.documents_dir."""
    base = Path(settings.documents_dir).resolve()
    target = Path(storage_reference).resolve()
    if not target.is_relative_to(base):
        raise HTTPException(status_code=403, detail="Invalid document storage reference")
    return target


async def list_documents(db: AsyncSession, policy_id: UUID) -> list[PolicyDocument]:
    res = await db.execute(
        select(PolicyDocument)
        .where(PolicyDocument.policy_id == policy_id)
        .order_by(PolicyDocument.uploaded_at.desc())
    )
    return list(res.scalars().all())


async def get_document_for_person(
    db: AsyncSession, person_id: UUID, doc_id: UUID
) -> tuple[PolicyDocument, InsurancePolicy] | None:
    res = await db.execute(
        select(PolicyDocument, InsurancePolicy)
        .join(InsurancePolicy, PolicyDocument.policy_id == InsurancePolicy.id)
        .where(
            PolicyDocument.id == doc_id,
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.is_deleted.is_(False),
        )
    )
    row = res.first()
    return (row[0], row[1]) if row else None


async def store_policy_document(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    upload: UploadFile,
    *,
    document_type: str = "other",
    issue_date: date | None = None,
    expiry_date: date | None = None,
    source: str = "user_upload",
) -> PolicyDocument:
    if document_type not in DOCUMENT_TYPES:
        raise HTTPException(status_code=422, detail=f"document_type must be one of {DOCUMENT_TYPES}")

    # Read with a hard cap so an oversized upload can't be fully buffered in
    # memory before the size check rejects it (same pattern as the statement
    # upload route).
    content = await upload.read(MAX_DOCUMENT_BYTES + 1)
    safe_name, _ext = validate_document_upload(upload.filename, len(content))
    file_hash = hashlib.sha256(content).hexdigest()

    existing_docs = await list_documents(db, policy.id)
    for existing in existing_docs:
        if isinstance(existing.metadata_, dict) and existing.metadata_.get("sha256") == file_hash:
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate document: '{existing.document_name}' with identical content is already attached.",
            )

    doc_id = uuid.uuid4()
    dest_dir = (Path(settings.documents_dir) / str(person_id) / str(policy.id)).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / f"{doc_id}_{safe_name}").resolve()
    base = Path(settings.documents_dir).resolve()
    if not dest_path.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Invalid file path")

    dest_path.write_bytes(content)

    doc = PolicyDocument(
        id=doc_id,
        policy_id=policy.id,
        document_type=document_type,
        document_name=safe_name,
        storage_reference=str(dest_path),
        content_type=upload.content_type,
        file_size=len(content),
        issue_date=issue_date,
        expiry_date=expiry_date,
        source=source,
        verification_status="unverified",
        metadata_={"sha256": file_hash},
    )
    db.add(doc)
    await db.flush()
    db.add(
        AuditEvent(
            event_type="insurance_document_uploaded",
            entity_type="policy_document",
            entity_id=doc.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "document_type": document_type, "file_size": len(content)},
        )
    )
    return doc


def record_document_download_audit(db: AsyncSession, person_id: UUID, doc: PolicyDocument) -> None:
    db.add(
        AuditEvent(
            event_type="insurance_document_downloaded",
            entity_type="policy_document",
            entity_id=doc.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(doc.policy_id), "document_type": doc.document_type},
        )
    )
