"""Statement Vault: private storage, SHA-256 dedup, listing, assign and delete."""

import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from api.core.config import settings
from api.models.holdings import Holding
from api.models.persons import Person
from api.routes.v1 import statement_vault as vault_route
from api.routes.v1.statement_vault import (
    assign_statement_document,
    delete_statement_document,
    list_statement_documents,
)
from api.schemas.statement_vault import AssignStatementRequest
from api.services.statement_vault import (
    document_bytes,
    store_statement_document,
    update_document_outcome,
)


async def _person_holding(db_session):
    person = Person(id=uuid.uuid4(), name="Vault Tester")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Regalia Gold", institution="HDFC Bank", currency="INR",
        is_asset=False, metadata_={"last4": "6520"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_store_dedup_list_and_delete(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))
    person, holding = await _person_holding(db_session)

    doc, created = await store_statement_document(
        db_session, person.id, "jan.pdf", b"PDFDATA-1", source="upload",
        holding_id=holding.id, content_type="application/pdf",
    )
    assert created is True
    assert doc.status == "unsupported"
    path = Path(doc.storage_path)
    assert path.is_file()
    assert path.is_relative_to(tmp_path)
    assert path.name.startswith(str(doc.id))

    # Same bytes again (even from another source/filename) → same row, no new file.
    dup, created_again = await store_statement_document(
        db_session, person.id, "copy-of-jan.pdf", b"PDFDATA-1", source="email"
    )
    assert created_again is False
    assert dup.id == doc.id
    assert len(list(tmp_path.rglob("*.pdf"))) == 1

    await update_document_outcome(
        db_session, doc, status="parsed", parser_name="HdfcCCPDFParser",
        parser_label="HDFC CC", inserted=2, skipped=1, statement_period="2026-12",
    )
    docs = await list_statement_documents(db_session, person.id)
    assert len(docs) == 1
    assert docs[0].status == "parsed"
    assert docs[0].holding_nickname == "Regalia Gold"
    assert docs[0].inserted == 2 and docs[0].skipped == 1
    assert docs[0].statement_period == "2026-12"
    assert document_bytes(doc) == b"PDFDATA-1"

    # Filter by status.
    assert await list_statement_documents(db_session, person.id, status="needs_account") == []
    assert len(await list_statement_documents(db_session, person.id, status="parsed")) == 1

    await delete_statement_document(doc.id, db_session, person.id)
    assert await list_statement_documents(db_session, person.id) == []
    assert not path.exists()


async def test_update_outcome_rejects_invalid_status(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))
    person, _ = await _person_holding(db_session)
    doc, _ = await store_statement_document(db_session, person.id, "a.csv", b"a,b", source="upload")
    with pytest.raises(ValueError):
        await update_document_outcome(db_session, doc, status="bogus")
    with pytest.raises(ValueError):
        await update_document_outcome(db_session, doc, storage_path="hijack")


async def test_assign_links_and_reparses(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))
    person, holding = await _person_holding(db_session)
    doc, _ = await store_statement_document(
        db_session, person.id, "stmt.pdf", b"STATEMENTBYTES", source="email",
        source_ref="gmail-1",
    )
    await update_document_outcome(db_session, doc, status="needs_account")

    calls = {}

    async def fake_ingest(db, holding_id, person_id, filename, content, candidate_passwords,
                          source="email", source_ref=None, run_categorization=True):
        calls.update(
            holding_id=holding_id, filename=filename, content=content,
            passwords=candidate_passwords, source_ref=source_ref,
        )
        return 3, 1

    monkeypatch.setattr(vault_route, "ingest_statement_bytes", fake_ingest)

    result = await assign_statement_document(
        doc.id, AssignStatementRequest(holding_id=holding.id, password="pw"), db_session, person.id
    )
    assert result.holding_id == holding.id
    assert result.holding_nickname == "Regalia Gold"
    assert result.status == "parsed"
    assert result.inserted == 3 and result.skipped == 1
    assert calls["holding_id"] == holding.id
    assert calls["content"] == b"STATEMENTBYTES"
    assert calls["passwords"][0] == "pw"
    assert calls["source_ref"] == f"vault:{doc.id}"


async def test_assign_failure_marks_document_failed(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))
    person, holding = await _person_holding(db_session)
    doc, _ = await store_statement_document(
        db_session, person.id, "stmt.pdf", b"UNKNOWN", source="upload",
    )
    await update_document_outcome(db_session, doc, status="unsupported")

    async def failing_ingest(*args, **kwargs):
        raise ValueError("No parser matched 'stmt.pdf'")

    monkeypatch.setattr(vault_route, "ingest_statement_bytes", failing_ingest)

    with pytest.raises(HTTPException) as exc:
        await assign_statement_document(
            doc.id, AssignStatementRequest(holding_id=holding.id), db_session, person.id
        )
    assert exc.value.status_code == 422
    await db_session.refresh(doc)
    assert doc.status == "failed"
    assert "No parser matched" in (doc.error or "")
    assert doc.holding_id == holding.id
