"""Insurance & Policies routes (core policies, premiums, documents, verification)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse

from api.core.deps import DB, PersonID
from api.repos import insurance as repo
from api.schemas.insurance import (
    DocumentAttestRequest,
    InsuranceDashboard,
    InsurancePolicyCreate,
    InsurancePolicyDetail,
    InsurancePolicyRead,
    InsurancePolicyUpdate,
    PolicyDocumentRead,
    PolicyMemberCreate,
    PolicyMemberRead,
    PolicyPremiumCreate,
    PolicyPremiumRead,
    PolicyPremiumUpdate,
    PolicyVerificationCreate,
    PolicyVerificationEventRead,
    PremiumReconcileResult,
    VerificationDecision,
    VerificationSummary,
)
from api.services import insurance as service
from api.services import insurance_documents as doc_service
from api.services import insurance_premiums as premium_service
from api.services import insurance_reconciliation as reconcile_service
from api.services import insurance_verification as verification_service

router = APIRouter()


async def _require_policy(db: DB, person_id: PersonID, policy_id: UUID):
    policy = await repo.get_policy(db, person_id, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    return policy


@router.get("/dashboard", response_model=InsuranceDashboard)
async def get_insurance_dashboard(person_id: PersonID, db: DB) -> InsuranceDashboard:
    return await service.build_dashboard(db, person_id)


@router.get("/policies", response_model=list[InsurancePolicyRead])
async def list_policies(
    person_id: PersonID,
    db: DB,
    policy_category: str | None = None,
    policy_type: str | None = None,
    policy_status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[InsurancePolicyRead]:
    policies = await repo.list_policies(
        db,
        person_id,
        policy_category=policy_category,
        policy_type=policy_type,
        policy_status=policy_status,
        limit=limit,
        offset=offset,
    )
    # Batch: one provenance query + one members query for the whole page,
    # not two per policy.
    return await service.to_policy_reads(db, policies)


@router.post("/policies", response_model=InsurancePolicyDetail, status_code=201)
async def create_policy(body: InsurancePolicyCreate, person_id: PersonID, db: DB) -> InsurancePolicyDetail:
    policy = await service.create_policy(db, person_id, body)
    return await service.to_policy_detail(db, policy)


@router.get("/policies/{policy_id}", response_model=InsurancePolicyDetail)
async def get_policy(policy_id: UUID, person_id: PersonID, db: DB) -> InsurancePolicyDetail:
    policy = await _require_policy(db, person_id, policy_id)
    return await service.to_policy_detail(db, policy)


@router.patch("/policies/{policy_id}", response_model=InsurancePolicyDetail)
async def update_policy(
    policy_id: UUID, body: InsurancePolicyUpdate, person_id: PersonID, db: DB
) -> InsurancePolicyDetail:
    policy = await _require_policy(db, person_id, policy_id)
    updated = await service.update_policy(db, person_id, policy, body)
    return await service.to_policy_detail(db, updated)


@router.delete("/policies/{policy_id}", status_code=204, response_class=Response)
async def delete_policy(policy_id: UUID, person_id: PersonID, db: DB):
    policy = await _require_policy(db, person_id, policy_id)
    await service.soft_delete_policy(db, person_id, policy)
    return Response(status_code=204)


@router.get("/policies/{policy_id}/members", response_model=list[PolicyMemberRead])
async def list_policy_members(policy_id: UUID, person_id: PersonID, db: DB) -> list[PolicyMemberRead]:
    await _require_policy(db, person_id, policy_id)
    members = await repo.list_members(db, policy_id)
    return [PolicyMemberRead.model_validate(m) for m in members]


@router.post("/policies/{policy_id}/members", response_model=PolicyMemberRead, status_code=201)
async def add_policy_member(
    policy_id: UUID, body: PolicyMemberCreate, person_id: PersonID, db: DB
) -> PolicyMemberRead:
    await _require_policy(db, person_id, policy_id)
    member = await repo.add_member(db, policy_id, **body.model_dump())
    await db.commit()
    await db.refresh(member)
    return PolicyMemberRead.model_validate(member)


@router.delete("/policies/{policy_id}/members/{member_id}", status_code=204, response_class=Response)
async def remove_policy_member(policy_id: UUID, member_id: UUID, person_id: PersonID, db: DB):
    await _require_policy(db, person_id, policy_id)
    deleted = await repo.delete_member(db, policy_id, member_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Member not found")
    await db.commit()
    return Response(status_code=204)


@router.get("/policies/{policy_id}/verification", response_model=list[PolicyVerificationEventRead])
async def list_policy_verification(
    policy_id: UUID, person_id: PersonID, db: DB
) -> list[PolicyVerificationEventRead]:
    await _require_policy(db, person_id, policy_id)
    events = await repo.list_verification_events(db, policy_id)
    return [PolicyVerificationEventRead.model_validate(e) for e in events]


@router.post("/policies/{policy_id}/verification", response_model=PolicyVerificationEventRead, status_code=201)
async def add_policy_verification(
    policy_id: UUID, body: PolicyVerificationCreate, person_id: PersonID, db: DB
) -> PolicyVerificationEventRead:
    policy = await _require_policy(db, person_id, policy_id)
    ev = await service.add_verification_record(db, person_id, policy, body)
    return PolicyVerificationEventRead.model_validate(ev)


@router.get("/policies/{policy_id}/premiums", response_model=list[PolicyPremiumRead])
async def list_policy_premiums(
    policy_id: UUID, person_id: PersonID, db: DB
) -> list[PolicyPremiumRead]:
    await _require_policy(db, person_id, policy_id)
    rows = await premium_service.list_premiums(db, policy_id)
    return [PolicyPremiumRead.model_validate(r) for r in rows]


@router.post("/policies/{policy_id}/premiums", response_model=PolicyPremiumRead, status_code=201)
async def add_policy_premium(
    policy_id: UUID, body: PolicyPremiumCreate, person_id: PersonID, db: DB
) -> PolicyPremiumRead:
    policy = await _require_policy(db, person_id, policy_id)
    row = await premium_service.create_or_update_manual_premium(db, person_id, policy, body)
    await db.commit()
    await db.refresh(row)
    return PolicyPremiumRead.model_validate(row)


@router.post("/policies/{policy_id}/premiums/generate", response_model=list[PolicyPremiumRead])
async def generate_policy_premiums(
    policy_id: UUID,
    person_id: PersonID,
    db: DB,
    lookahead_days: int = Query(default=60, ge=1, le=365),
) -> list[PolicyPremiumRead]:
    policy = await _require_policy(db, person_id, policy_id)
    created = await premium_service.generate_premium_occurrences(
        db, person_id, policy, lookahead_days=lookahead_days
    )
    await db.commit()
    for row in created:
        await db.refresh(row)
    return [PolicyPremiumRead.model_validate(r) for r in created]


@router.patch("/premiums/{premium_id}", response_model=PolicyPremiumRead)
async def update_policy_premium(
    premium_id: UUID, body: PolicyPremiumUpdate, person_id: PersonID, db: DB
) -> PolicyPremiumRead:
    found = await premium_service.get_premium_for_person(db, person_id, premium_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Premium record not found")
    premium, policy = found
    updated = await premium_service.update_premium(db, person_id, policy, premium, body)
    await db.commit()
    await db.refresh(updated)
    return PolicyPremiumRead.model_validate(updated)


@router.post("/premiums/reconcile", response_model=PremiumReconcileResult)
async def reconcile_policy_premiums(
    person_id: PersonID,
    db: DB,
    policy_id: UUID | None = None,
) -> PremiumReconcileResult:
    if policy_id is not None:
        await _require_policy(db, person_id, policy_id)
    res = await reconcile_service.suggest_or_reconcile_premiums(db, person_id, policy_id=policy_id)
    await db.commit()
    return res


@router.get("/policies/{policy_id}/documents", response_model=list[PolicyDocumentRead])
async def list_policy_documents(
    policy_id: UUID, person_id: PersonID, db: DB
) -> list[PolicyDocumentRead]:
    await _require_policy(db, person_id, policy_id)
    docs = await doc_service.list_documents(db, policy_id)
    return [PolicyDocumentRead.model_validate(d) for d in docs]


@router.post("/policies/{policy_id}/documents", response_model=PolicyDocumentRead, status_code=201)
async def upload_policy_document(
    policy_id: UUID,
    person_id: PersonID,
    db: DB,
    file: UploadFile = File(...),
    document_type: str = Form("other"),
    issue_date: date | None = Form(None),
    expiry_date: date | None = Form(None),
) -> PolicyDocumentRead:
    policy = await _require_policy(db, person_id, policy_id)
    doc = await doc_service.store_policy_document(
        db,
        person_id,
        policy,
        file,
        document_type=document_type,
        issue_date=issue_date,
        expiry_date=expiry_date,
    )
    await db.commit()
    await db.refresh(doc)
    return PolicyDocumentRead.model_validate(doc)


_SAFE_DOWNLOAD_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


@router.get("/documents/{doc_id}/download")
async def download_policy_document(doc_id: UUID, person_id: PersonID, db: DB):
    found = await doc_service.get_document_for_person(db, person_id, doc_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Document not found")
    doc, _policy = found
    path = doc_service.resolve_private_document_path(doc.storage_reference)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file missing from storage")
    doc_service.record_document_download_audit(db, person_id, doc)
    await db.commit()
    media_type = _SAFE_DOWNLOAD_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(
        path=str(path),
        media_type=media_type,
        filename=doc.document_name,
    )


@router.post("/parse-preview")
async def parse_insurance_preview(
    person_id: PersonID,
    file: UploadFile = File(...),
    password: str | None = Form(None),
) -> dict:
    """Parse an insurance policy schedule or receipt PDF without creating a policy."""
    import tempfile
    from pathlib import Path
    from parsers.insurance_pdf import (
        PDFPasswordRequiredError,
        PDFScannedError,
        parse_insurance_policy_pdf,
    )

    filename = file.filename or "policy.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Only PDF files are supported for parsing")
    content = await file.read(doc_service.MAX_DOCUMENT_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > doc_service.MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 20 MB limit")

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        parsed = parse_insurance_policy_pdf(tmp_path, password=password or None)
    except PDFPasswordRequiredError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PDFScannedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Could not read this PDF: {exc}",
        ) from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    if parsed is None:
        raise HTTPException(status_code=422, detail="Could not recognize this insurance policy PDF format")
    return parsed.to_dict()


@router.post("/policies/{policy_id}/documents/{doc_id}/verify")
async def verify_policy_with_document(
    policy_id: UUID,
    doc_id: UUID,
    person_id: PersonID,
    db: DB,
    password: str | None = Body(None, embed=True),
) -> dict:
    """Parse an uploaded policy PDF and compare extracted fields against the policy record."""
    from decimal import Decimal
    from parsers.insurance_pdf import (
        PDFPasswordRequiredError,
        PDFScannedError,
        parse_insurance_policy_pdf,
    )

    policy = await _require_policy(db, person_id, policy_id)
    found = await doc_service.get_document_for_person(db, person_id, doc_id)
    if found is None or found[1].id != policy.id:
        raise HTTPException(status_code=404, detail="Document not found for this policy")
    doc, _ = found
    path = doc_service.resolve_private_document_path(doc.storage_reference)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file missing from storage")

    try:
        parsed = parse_insurance_policy_pdf(path, password=password or None)
    except PDFPasswordRequiredError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PDFScannedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Could not read this PDF: {exc}",
        ) from exc
    if parsed is None:
        raise HTTPException(status_code=422, detail="Could not recognize this insurance policy PDF format")

    extracted = parsed.to_dict()
    compare_fields = (
        "policy_number",
        "policy_name",
        "policy_type",
        "policy_owner",
        "sum_assured",
        "premium_amount",
        "premium_frequency",
        "commencement_date",
        "expiry_date",
    )
    matches: list[dict] = []
    conflicts: list[dict] = []
    missing_on_policy: list[dict] = []

    def _norm(field_name: str, val: object) -> str | None:
        if val is None or str(val).strip() == "":
            return None
        s = str(val).strip()
        if field_name in ("sum_assured", "premium_amount"):
            try:
                return str(Decimal(s.replace(",", "")).quantize(Decimal("0.01")))
            except Exception:
                return s
        return s.lower()

    for f in compare_fields:
        doc_val = extracted.get(f)
        if doc_val is None or str(doc_val).strip() == "":
            continue
        pol_raw = getattr(policy, f, None)
        pol_norm = _norm(f, pol_raw)
        doc_norm = _norm(f, doc_val)
        if pol_norm is None:
            missing_on_policy.append({"field": f, "doc_value": str(doc_val)})
        elif pol_norm == doc_norm:
            matches.append({"field": f, "policy_value": str(pol_raw), "doc_value": str(doc_val)})
        else:
            conflicts.append({"field": f, "policy_value": str(pol_raw), "doc_value": str(doc_val)})

    return {
        "extracted": extracted,
        "matches": matches,
        "conflicts": conflicts,
        "missing_on_policy": missing_on_policy,
    }


@router.post("/policies/{policy_id}/documents/{doc_id}/attest", response_model=list[PolicyVerificationEventRead])
async def attest_policy_with_document(
    policy_id: UUID,
    doc_id: UUID,
    body: DocumentAttestRequest,
    person_id: PersonID,
    db: DB,
) -> list[PolicyVerificationEventRead]:
    policy = await _require_policy(db, person_id, policy_id)
    found = await doc_service.get_document_for_person(db, person_id, doc_id)
    if found is None or found[1].id != policy.id:
        raise HTTPException(status_code=404, detail="Document not found for this policy")
    doc, _ = found
    events = await verification_service.attest_fields_with_document(db, person_id, policy, doc, body)
    await db.commit()
    for ev in events:
        await db.refresh(ev)
    return [PolicyVerificationEventRead.model_validate(ev) for ev in events]


@router.get("/verification/summary", response_model=VerificationSummary)
async def get_insurance_verification_summary(person_id: PersonID, db: DB) -> VerificationSummary:
    return await verification_service.get_verification_summary(db, person_id)


@router.post("/verification/{event_id}/confirm", response_model=PolicyVerificationEventRead)
async def confirm_verification(
    event_id: UUID, body: VerificationDecision, person_id: PersonID, db: DB
) -> PolicyVerificationEventRead:
    ev = await verification_service.confirm_verification_event(db, person_id, event_id, body)
    await db.commit()
    await db.refresh(ev)
    return PolicyVerificationEventRead.model_validate(ev)


@router.post("/verification/{event_id}/reject", response_model=PolicyVerificationEventRead)
async def reject_verification(
    event_id: UUID, body: VerificationDecision, person_id: PersonID, db: DB
) -> PolicyVerificationEventRead:
    ev = await verification_service.reject_verification_event(db, person_id, event_id, body)
    await db.commit()
    await db.refresh(ev)
    return PolicyVerificationEventRead.model_validate(ev)
