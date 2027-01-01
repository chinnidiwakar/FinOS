from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.models.statement_vault import StatementDocument
from api.routes.v1.statements import _password_candidates
from api.schemas.statement_vault import AssignStatementRequest, StatementDocumentRead
from api.services.statement_ingest import ingest_statement_bytes
from api.services.statement_vault import (
    delete_document,
    document_bytes,
    get_document_for_person,
    list_documents,
    resolve_statement_path,
    statement_content_type,
    update_document_outcome,
)
from api.repos.holdings import get_holding

router = APIRouter()


def _to_read(doc: StatementDocument, holding: Holding | None) -> StatementDocumentRead:
    return StatementDocumentRead(
        id=doc.id,
        filename=doc.filename,
        source=doc.source,
        content_type=doc.content_type,
        file_size=doc.file_size,
        sha256=doc.sha256,
        statement_period=doc.statement_period,
        parser_name=doc.parser_name,
        parser_label=doc.parser_label,
        status=doc.status,
        error=doc.error,
        inserted=doc.inserted,
        skipped=doc.skipped,
        holding_id=doc.holding_id,
        holding_nickname=holding.nickname if holding else None,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


@router.get("", response_model=list[StatementDocumentRead])
async def list_statement_documents(
    db: DB,
    person_id: PersonID,
    status: str | None = Query(default=None),
    holding_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    limit = limit if isinstance(limit, int) else 100
    offset = offset if isinstance(offset, int) else 0
    status = status if isinstance(status, str) else None
    holding_id = holding_id if isinstance(holding_id, UUID) else None
    docs = await list_documents(
        db, person_id, status=status, holding_id=holding_id, limit=limit, offset=offset
    )
    ids = {d.holding_id for d in docs if d.holding_id}
    holdings = {
        h.id: h
        for h in (
            await db.execute(select(Holding).where(Holding.id.in_(ids)))
        ).scalars()
    } if ids else {}
    return [_to_read(d, holdings.get(d.holding_id)) for d in docs]


@router.get("/{doc_id}/download")
async def download_statement_document(doc_id: UUID, db: DB, person_id: PersonID):
    doc = await get_document_for_person(db, person_id, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    path = resolve_statement_path(doc.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file missing from storage")
    return FileResponse(
        path=str(path),
        media_type=statement_content_type(doc.filename),
        filename=doc.filename,
    )


@router.delete("/{doc_id}", status_code=204)
async def delete_statement_document(doc_id: UUID, db: DB, person_id: PersonID):
    doc = await get_document_for_person(db, person_id, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    await delete_document(db, doc)
    return None


@router.post("/{doc_id}/assign", response_model=StatementDocumentRead)
async def assign_statement_document(
    doc_id: UUID, body: AssignStatementRequest, db: DB, person_id: PersonID
):
    doc = await get_document_for_person(db, person_id, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    holding = await get_holding(db, body.holding_id, person_id)
    if holding is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    doc.holding_id = holding.id
    await db.commit()

    if doc.status != "parsed":
        try:
            content = document_bytes(doc)
            suffix = "." + doc.filename.rsplit(".", 1)[-1].lower() if "." in doc.filename else ""
            if suffix == ".pdf":
                candidates = await _password_candidates(db, person_id, holding, body.password or None)
                candidate_passwords = [pw for pw in candidates if pw]
            else:
                candidate_passwords = [body.password] if body.password else []
            inserted, skipped = await ingest_statement_bytes(
                db,
                holding_id=holding.id,
                person_id=person_id,
                filename=doc.filename,
                content=content,
                candidate_passwords=candidate_passwords,
                source="manual",
                source_ref=f"vault:{doc.id}",
            )
            await update_document_outcome(
                db,
                doc,
                status="parsed",
                error=None,
                inserted=doc.inserted + inserted,
                skipped=doc.skipped + skipped,
                holding_id=holding.id,
            )
        except ValueError as exc:
            await update_document_outcome(
                db, doc, status="failed", error=str(exc)[:500]
            )
            raise HTTPException(status_code=422, detail=str(exc))
    return _to_read(doc, holding)
