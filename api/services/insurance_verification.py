"""Verification workflow, conflict detection, and freshness summary services."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent
from api.models.insurance import InsurancePolicy, PolicyDataSource, PolicyVerificationEvent
from api.repos import insurance as repo
from api.schemas.insurance import (
    PolicyVerificationEventRead,
    VerificationDecision,
    VerificationSummary,
)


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
    for p in policies:
        sources = await repo.list_data_sources(db, p.id)
        events = await repo.list_verification_events(db, p.id)
        statuses = {s.verification_status for s in sources} | {e.verification_status for e in events}
        if "conflicting_data" in statuses:
            counts["conflicting_data"] += 1
        elif "expired_information" in statuses:
            counts["expired_information"] += 1
        elif "review_due" in statuses:
            counts["review_due"] += 1
        elif "verified" in statuses:
            counts["verified"] += 1
        elif "recently_updated" in statuses:
            counts["recently_updated"] += 1
        else:
            counts["unverified"] += 1

    pending_res = await db.execute(
        select(PolicyVerificationEvent)
        .join(InsurancePolicy, PolicyVerificationEvent.policy_id == InsurancePolicy.id)
        .where(
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.deleted_at.is_(None),
            PolicyVerificationEvent.confirmed_at.is_(None),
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
            InsurancePolicy.deleted_at.is_(None),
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
    now = datetime.now(timezone.utc)
    ev.accepted_value = decision.accepted_value or ev.proposed_value or ev.previous_value
    ev.verification_status = "verified"
    ev.confirmed_at = now
    ev.confirmed_by = "user"

    # Record/update authoritative source entry for this field.
    src_res = await db.execute(
        select(PolicyDataSource).where(
            PolicyDataSource.policy_id == policy.id,
            PolicyDataSource.field_name == ev.field_name,
        )
    )
    src = src_res.scalars().first()
    if src is None:
        src = PolicyDataSource(
            policy_id=policy.id,
            field_name=ev.field_name,
            source_type=ev.source_type,
            source_reference=ev.source_reference,
            source_timestamp=now,
            verified_at=now,
            confidence_score=1.0,
            verification_status="verified",
            extracted_value=ev.accepted_value,
        )
        db.add(src)
    else:
        src.verification_status = "verified"
        src.verified_at = now
        src.extracted_value = ev.accepted_value

    await db.flush()
    db.add(
        AuditEvent(
            event_type="insurance_verification_confirmed",
            entity_type="policy_verification_event",
            entity_id=str(ev.id),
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
            entity_id=str(ev.id),
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "field_name": ev.field_name, "notes": decision.notes},
        )
    )
    return ev
