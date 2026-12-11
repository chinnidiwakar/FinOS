"""Verification workflow, conflict detection, and freshness summary services."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent
from api.models.insurance import InsurancePolicy, PolicyDataSource, PolicyDocument, PolicyVerificationEvent
from api.repos import insurance as repo
from api.schemas.insurance import (
    DocumentAttestRequest,
    PolicyVerificationEventRead,
    VerificationDecision,
    VerificationSummary,
)
from api.services.insurance import AUTHORITATIVE_SOURCE_TYPES, _PROVENANCE_FIELDS, derive_policy_verification_summary


def should_replace_source(
    existing_timestamp: datetime | None, incoming_timestamp: datetime | None
) -> bool:
    """Return False if older evidence tries to overwrite newer verified evidence."""
    if existing_timestamp is None:
        return True
    if incoming_timestamp is None:
        return False
    return incoming_timestamp >= existing_timestamp


def detect_conflict(existing_value: str | None, incoming_value: str | None) -> bool:
    """Return True when two non-empty field values disagree after normalization."""
    if not existing_value or not incoming_value:
        return False
    return existing_value.strip().lower() != incoming_value.strip().lower()


async def get_verification_summary(db: AsyncSession, person_id: UUID) -> VerificationSummary:
    policies = await repo.list_policies(db, person_id)
    counts = {
        "verified": 0,
        "recently_updated": 0,
        "review_due": 0,
        "unverified": 0,
        "conflicting_data": 0,
        "expired_information": 0,
    }
    # Batch provenance for all policies in one query (was one per policy).
    sources_by_policy = await repo.list_data_sources_for_policies(
        db, [p.id for p in policies]
    )
    for p in policies:
        sources = sources_by_policy.get(p.id, [])
        overall, _, _ = derive_policy_verification_summary(sources)
        if overall in counts:
            counts[overall] += 1
        else:
            counts["unverified"] += 1

    pending_res = await db.execute(
        select(PolicyVerificationEvent)
        .join(InsurancePolicy, PolicyVerificationEvent.policy_id == InsurancePolicy.id)
        .where(
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.is_deleted.is_(False),
            PolicyVerificationEvent.confirmed_at.is_(None),
            PolicyVerificationEvent.source_type != "manual_entry",
            PolicyVerificationEvent.verification_status.in_(
                ("review_due", "conflicting_data", "recently_updated", "unverified")
            ),
        )
        .order_by(PolicyVerificationEvent.detected_at.desc())
        .limit(50)
    )
    pending = [PolicyVerificationEventRead.model_validate(e) for e in pending_res.scalars().all()]

    return VerificationSummary(
        total_policies=len(policies),
        verified=counts["verified"],
        recently_updated=counts["recently_updated"],
        review_due=counts["review_due"],
        unverified=counts["unverified"],
        conflicting_data=counts["conflicting_data"],
        expired_information=counts["expired_information"],
        pending_events=pending,
    )


async def _get_event_for_person(
    db: AsyncSession, person_id: UUID, event_id: UUID
) -> tuple[PolicyVerificationEvent, InsurancePolicy]:
    res = await db.execute(
        select(PolicyVerificationEvent, InsurancePolicy)
        .join(InsurancePolicy, PolicyVerificationEvent.policy_id == InsurancePolicy.id)
        .where(
            PolicyVerificationEvent.id == event_id,
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.is_deleted.is_(False),
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Verification event not found")
    return row[0], row[1]


async def confirm_verification_event(
    db: AsyncSession,
    person_id: UUID,
    event_id: UUID,
    decision: VerificationDecision,
) -> PolicyVerificationEvent:
    ev, policy = await _get_event_for_person(db, person_id, event_id)
    doc: PolicyDocument | None = None
    if decision.evidence_document_id is not None:
        doc_res = await db.execute(
            select(PolicyDocument).where(
                PolicyDocument.id == decision.evidence_document_id,
                PolicyDocument.policy_id == policy.id,
            )
        )
        doc = doc_res.scalar_one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Supporting document not found for this policy")

    effective_source_type = "official_document" if doc is not None else ev.source_type
    if effective_source_type not in AUTHORITATIVE_SOURCE_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Manual entries cannot be marked verified without supporting insurer evidence (document, email, or API).",
        )

    now = datetime.now(timezone.utc)
    ev.accepted_value = decision.accepted_value or ev.proposed_value or ev.previous_value
    ev.verification_status = "verified"
    ev.confirmed_at = now
    ev.confirmed_by = "user"
    if doc is not None:
        ev.source_type = "official_document"
        ev.source_reference = f"doc:{doc.id}"

    # Insert or update the specific authoritative source record (preserving distinct sources).
    source_ref = ev.source_reference or (f"doc:{doc.id}" if doc is not None else f"event:{ev.id}")
    meta = (
        {"sha256": doc.metadata_.get("sha256"), "document_name": doc.document_name, "document_type": doc.document_type}
        if doc is not None and isinstance(doc.metadata_, dict)
        else {}
    )
    src_res = await db.execute(
        select(PolicyDataSource).where(
            PolicyDataSource.policy_id == policy.id,
            PolicyDataSource.field_name == ev.field_name,
            PolicyDataSource.source_type == effective_source_type,
            PolicyDataSource.source_reference == source_ref,
        )
    )
    src = src_res.scalars().first()
    if src is None:
        src = PolicyDataSource(
            policy_id=policy.id,
            field_name=ev.field_name,
            source_type=effective_source_type,
            source_reference=source_ref,
            source_timestamp=now,
            verified_at=now,
            confidence_score=0.75,
            verification_status="verified",
            extracted_value=ev.accepted_value,
            metadata_=meta,
        )
        db.add(src)
    else:
        src.verification_status = "verified"
        src.verified_at = now
        src.extracted_value = ev.accepted_value
        if meta:
            src.metadata_ = meta

    await db.flush()
    db.add(
        AuditEvent(
            event_type="insurance_verification_confirmed",
            entity_type="policy_verification_event",
            entity_id=ev.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "field_name": ev.field_name, "notes": decision.notes},
        )
    )
    return ev


async def reject_verification_event(
    db: AsyncSession,
    person_id: UUID,
    event_id: UUID,
    decision: VerificationDecision,
) -> PolicyVerificationEvent:
    ev, policy = await _get_event_for_person(db, person_id, event_id)
    now = datetime.now(timezone.utc)
    ev.accepted_value = ev.previous_value
    ev.verification_status = "rejected"
    ev.confirmed_at = now
    ev.confirmed_by = "user"
    await db.flush()
    db.add(
        AuditEvent(
            event_type="insurance_verification_rejected",
            entity_type="policy_verification_event",
            entity_id=ev.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "field_name": ev.field_name, "notes": decision.notes},
        )
    )
    return ev


async def attest_fields_with_document(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    doc: PolicyDocument,
    body: DocumentAttestRequest,
) -> list[PolicyVerificationEvent]:
    """Verify populated policy fields against an uploaded official insurer document (deduped by doc/sha256)."""
    now = datetime.now(timezone.utc)
    target_fields = [f for f in (body.field_names or list(_PROVENANCE_FIELDS)) if f in _PROVENANCE_FIELDS]
    if not target_fields:
        raise HTTPException(status_code=400, detail="No valid provenance fields specified")

    doc_sha = doc.metadata_.get("sha256") if isinstance(doc.metadata_, dict) else None
    source_ref = f"doc:{doc.id}"
    meta = {
        "document_name": doc.document_name,
        "document_type": doc.document_type,
        **({"sha256": doc_sha} if doc_sha else {}),
    }

    existing_sources = await repo.list_data_sources(db, policy.id)
    events: list[PolicyVerificationEvent] = []

    for field in target_fields:
        val = getattr(policy, field)
        if val is None:
            continue
        val_str = str(val)

        # Deduplicate against any existing source with same doc ref or same sha256 on this field.
        dup = next(
            (
                s for s in existing_sources
                if s.field_name == field
                and s.source_type == "official_document"
                and (
                    s.source_reference == source_ref
                    or (doc_sha and isinstance(s.metadata_, dict) and s.metadata_.get("sha256") == doc_sha)
                )
            ),
            None,
        )
        if dup is None:
            db.add(
                PolicyDataSource(
                    policy_id=policy.id,
                    field_name=field,
                    source_type="official_document",
                    source_reference=source_ref,
                    source_timestamp=now,
                    verified_at=now,
                    confidence_score=0.75,
                    verification_status="verified",
                    extracted_value=val_str,
                    metadata_=meta,
                )
            )
            ev = PolicyVerificationEvent(
                policy_id=policy.id,
                field_name=field,
                previous_value=val_str,
                proposed_value=val_str,
                accepted_value=val_str,
                source_type="official_document",
                source_reference=source_ref,
                event_type="Document Evidence Linked",
                confirmed_at=now,
                confirmed_by="user",
                verification_status="verified",
            )
            db.add(ev)
            events.append(ev)

    doc.verification_status = "verified"
    await db.flush()
    db.add(
        AuditEvent(
            event_type="insurance_document_attested",
            entity_type="policy_document",
            entity_id=doc.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "fields": [e.field_name for e in events], "notes": body.notes},
        )
    )
    return events
