"""Service layer for Insurance & Policies: creation, provenance, and dashboard metrics."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent
from api.models.insurance import (
    HealthPolicyDetails,
    InsurancePolicy,
    LifePolicyDetails,
    PolicyDataSource,
    PolicyInsuredMember,
    PolicyVerificationEvent,
)
from api.repos import insurance as repo
from api.schemas.insurance import (
    ConsolidatedFieldProvenance,
    InsuranceDashboard,
    InsurancePolicyCreate,
    InsurancePolicyDetail,
    InsurancePolicyRead,
    InsurancePolicyUpdate,
    PolicyDataSourceRead,
    PolicyVerificationCreate,
)

AUTHORITATIVE_SOURCE_TYPES = frozenset({
    "official_document",
    "insurer_document",
    "insurer_email",
    "insurer_api",
    "eia_export",
})

_ANNUAL_MULTIPLIER = {
    "monthly": Decimal("12"),
    "quarterly": Decimal("4"),
    "half_yearly": Decimal("2"),
    "yearly": Decimal("1"),
}

_PROVENANCE_FIELDS = (
    "policy_status",
    "sum_assured",
    "premium_amount",
    "next_premium_date",
    "expiry_date",
    "maturity_date",
)


def annualize_premium(amount: Decimal | None, frequency: str) -> Decimal:
    """Normalize recurring premium frequency to an annual equivalent; single-premium returns 0."""
    if amount is None or frequency == "single":
        return Decimal("0")
    mult = _ANNUAL_MULTIPLIER.get(frequency, Decimal("1"))
    return amount * mult


def health_policy_cover(
    policy: InsurancePolicy,
    health_details: HealthPolicyDetails | None,
) -> Decimal:
    """
    Return the effective health cover for one active policy without double-counting
    floater coverage across insured members.
    """
    if health_details is not None:
        for val in (
            health_details.floater_sum_insured,
            health_details.total_sum_insured,
            health_details.individual_sum_insured,
        ):
            if val is not None:
                return Decimal(val)
    return Decimal(policy.sum_assured) if policy.sum_assured is not None else Decimal("0")


def life_policy_cover(
    policy: InsurancePolicy,
    life_details: LifePolicyDetails | None,
) -> Decimal:
    if life_details is not None and life_details.basic_sum_assured is not None:
        return Decimal(life_details.basic_sum_assured)
    return Decimal(policy.sum_assured) if policy.sum_assured is not None else Decimal("0")


def _dedup_source_key(src: PolicyDataSource) -> str:
    meta = getattr(src, "metadata_", None) or {}
    if isinstance(meta, dict) and meta.get("sha256"):
        return f"sha256:{meta['sha256']}"
    if src.source_reference:
        return f"{src.source_type}:{src.source_reference}"
    return f"{src.source_type}:{src.id}"


def _confidence_for_source_count(count: int) -> Decimal:
    if count >= 3:
        return Decimal("0.980")
    if count == 2:
        return Decimal("0.900")
    if count == 1:
        return Decimal("0.750")
    return Decimal("0.300")


def _latest_source(sources: list[PolicyDataSource]) -> PolicyDataSource:
    def recency(s: PolicyDataSource) -> datetime:
        ts = s.verified_at or s.source_timestamp
        if ts is None:
            return datetime.min.replace(tzinfo=timezone.utc)
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    return max(sources, key=recency)


def consolidate_field_provenance(sources: list[PolicyDataSource]) -> list[ConsolidatedFieldProvenance]:
    """Group field provenance, deduplicate corroborating evidence, and score confidence."""
    by_field: dict[str, list[PolicyDataSource]] = {}
    for s in sources:
        by_field.setdefault(s.field_name, []).append(s)

    out: list[ConsolidatedFieldProvenance] = []
    for field_name, field_sources in by_field.items():
        auth_by_key: dict[str, PolicyDataSource] = {}
        for s in field_sources:
            if s.source_type in AUTHORITATIVE_SOURCE_TYPES and s.verification_status in ("verified", "recently_updated"):
                auth_by_key[_dedup_source_key(s)] = s

        deduped_auth = list(auth_by_key.values())
        if deduped_auth:
            distinct_vals = {
                (s.extracted_value or "").strip().lower()
                for s in deduped_auth
                if s.extracted_value is not None
            }
            if len(distinct_vals) > 1:
                status = "conflicting_data"
                confidence = Decimal("0.400")
                current_val = _latest_source(deduped_auth).extracted_value
            else:
                status = "verified"
                confidence = _confidence_for_source_count(len(deduped_auth))
                latest = _latest_source(deduped_auth)
                current_val = latest.extracted_value
            out.append(
                ConsolidatedFieldProvenance(
                    field_name=field_name,
                    current_value=current_val,
                    verification_status=status,
                    confidence_score=confidence,
                    source_count=len(deduped_auth),
                    sources=[PolicyDataSourceRead.model_validate(s) for s in deduped_auth if s.id is not None],
                )
            )
        else:
            latest_manual = _latest_source(field_sources)
            out.append(
                ConsolidatedFieldProvenance(
                    field_name=field_name,
                    current_value=latest_manual.extracted_value,
                    verification_status="unverified",
                    confidence_score=Decimal("0.300"),
                    source_count=0,
                    sources=[PolicyDataSourceRead.model_validate(s) for s in field_sources if s.id is not None],
                )
            )
    return out


def derive_policy_verification_summary(
    sources: list[PolicyDataSource],
    consolidated: list[ConsolidatedFieldProvenance] | None = None,
) -> tuple[str, datetime | None, str | None]:
    """Summarize field-level sources into a policy-level freshness status.

    Invariant: manual_entry alone can NEVER produce 'verified'.

    `consolidated` may be passed when the caller already computed it (the detail
    view needs it for its response), so the consolidation isn't done twice.
    """
    if not sources:
        return "unverified", None, None

    if consolidated is None:
        consolidated = consolidate_field_provenance(sources)
    statuses = {c.verification_status for c in consolidated}
    raw_statuses = {s.verification_status for s in sources}

    if "conflicting_data" in statuses or "conflicting_data" in raw_statuses:
        overall = "conflicting_data"
    elif "expired_information" in raw_statuses:
        overall = "expired_information"
    elif "review_due" in raw_statuses:
        overall = "review_due"
    elif "recently_updated" in raw_statuses:
        overall = "recently_updated"
    elif consolidated and all(c.verification_status == "verified" for c in consolidated):
        overall = "verified"
    else:
        overall = "unverified"

    verified_sources = [
        s for s in sources
        if s.verified_at is not None and s.source_type in AUTHORITATIVE_SOURCE_TYPES and s.verification_status == "verified"
    ]
    if verified_sources:
        latest = max(verified_sources, key=lambda s: s.verified_at)  # type: ignore[arg-type, return-value]
        return overall, latest.verified_at, latest.source_type
    return overall, None, sources[0].source_type


def _record_audit(
    db: AsyncSession,
    *,
    event_type: str,
    policy_id: UUID,
    person_id: UUID,
    payload: dict,
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            entity_type="insurance_policy",
            entity_id=policy_id,
            person_id=person_id,
            actor="user",
            payload=payload,
        )
    )


async def create_policy(
    db: AsyncSession,
    person_id: UUID,
    data: InsurancePolicyCreate,
) -> InsurancePolicy:
    now = datetime.now(timezone.utc)
    policy = InsurancePolicy(
        person_id=person_id,
        provider=data.provider.strip(),
        policy_number_encrypted=repo.encrypt_policy_number(data.policy_number),
        policy_number_masked=repo.mask_policy_number(data.policy_number),
        policy_name=data.policy_name.strip(),
        policy_category=data.policy_category,
        policy_type=data.policy_type.strip(),
        policy_owner=data.policy_owner.strip(),
        commencement_date=data.commencement_date,
        expiry_date=data.expiry_date,
        maturity_date=data.maturity_date,
        sum_assured=data.sum_assured,
        premium_amount=data.premium_amount,
        premium_frequency=data.premium_frequency,
        next_premium_date=data.next_premium_date,
        grace_period_days=data.grace_period_days,
        policy_status=data.policy_status,
        currency=data.currency.upper(),
        notes=data.notes,
    )
    db.add(policy)
    await db.flush()

    if data.health_details is not None:
        db.add(HealthPolicyDetails(policy_id=policy.id, **data.health_details.model_dump()))
    if data.life_details is not None:
        db.add(LifePolicyDetails(policy_id=policy.id, **data.life_details.model_dump()))
    for m in data.members:
        db.add(PolicyInsuredMember(policy_id=policy.id, **m.model_dump()))

    # Manual entry must always be marked unverified — never green-badged on save.
    for field in _PROVENANCE_FIELDS:
        val = getattr(policy, field)
        if val is None:
            continue
        val_str = str(val)
        db.add(
            PolicyDataSource(
                policy_id=policy.id,
                field_name=field,
                source_type="manual_entry",
                source_timestamp=now,
                confidence_score=Decimal("0.300"),
                verification_status="unverified",
                extracted_value=val_str,
            )
        )
        db.add(
            PolicyVerificationEvent(
                policy_id=policy.id,
                field_name=field,
                previous_value=None,
                proposed_value=val_str,
                accepted_value=val_str,
                source_type="manual_entry",
                event_type="Initial Entry",
                confirmed_at=now,
                confirmed_by="user",
                verification_status="unverified",
            )
        )

    _record_audit(
        db,
        event_type="insurance_policy.created",
        policy_id=policy.id,
        person_id=person_id,
        payload={"provider": policy.provider, "policy_category": policy.policy_category},
    )
    await db.commit()
    await db.refresh(policy)
    return policy


async def update_policy(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    data: InsurancePolicyUpdate,
) -> InsurancePolicy:
    now = datetime.now(timezone.utc)
    updates = data.model_dump(exclude_unset=True, exclude={"health_details", "life_details", "policy_number"})

    if "policy_number" in data.model_fields_set:
        policy.policy_number_encrypted = repo.encrypt_policy_number(data.policy_number)
        policy.policy_number_masked = repo.mask_policy_number(data.policy_number)

    for k, v in updates.items():
        old_val = getattr(policy, k)
        if old_val != v:
            setattr(policy, k, v)
            if k in _PROVENANCE_FIELDS:
                val_str = str(v) if v is not None else None
                db.add(
                    PolicyDataSource(
                        policy_id=policy.id,
                        field_name=k,
                        source_type="manual_entry",
                        source_timestamp=now,
                        confidence_score=Decimal("0.300"),
                        verification_status="unverified",
                        extracted_value=val_str,
                    )
                )
                db.add(
                    PolicyVerificationEvent(
                        policy_id=policy.id,
                        field_name=k,
                        previous_value=str(old_val) if old_val is not None else None,
                        proposed_value=val_str,
                        accepted_value=val_str,
                        source_type="manual_entry",
                        event_type="Field Updated",
                        confirmed_at=now,
                        confirmed_by="user",
                        verification_status="unverified",
                    )
                )

    if data.health_details is not None:
        existing_h = await repo.get_health_details(db, policy.id)
        if existing_h is None:
            db.add(HealthPolicyDetails(policy_id=policy.id, **data.health_details.model_dump()))
        else:
            for k, v in data.health_details.model_dump(exclude_unset=True).items():
                setattr(existing_h, k, v)

    if data.life_details is not None:
        existing_l = await repo.get_life_details(db, policy.id)
        if existing_l is None:
            db.add(LifePolicyDetails(policy_id=policy.id, **data.life_details.model_dump()))
        else:
            for k, v in data.life_details.model_dump(exclude_unset=True).items():
                setattr(existing_l, k, v)

    _record_audit(
        db,
        event_type="insurance_policy.updated",
        policy_id=policy.id,
        person_id=person_id,
        payload={"updated_fields": sorted(updates.keys())},
    )
    await db.commit()
    await db.refresh(policy)
    return policy


async def soft_delete_policy(db: AsyncSession, person_id: UUID, policy: InsurancePolicy) -> None:
    policy.is_deleted = True
    _record_audit(
        db,
        event_type="insurance_policy.deleted",
        policy_id=policy.id,
        person_id=person_id,
        payload={"policy_name": policy.policy_name},
    )
    await db.commit()


async def add_verification_record(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    data: PolicyVerificationCreate,
) -> PolicyVerificationEvent:
    now = datetime.now(timezone.utc)
    verified_at = now if data.verification_status == "verified" else None
    db.add(
        PolicyDataSource(
            policy_id=policy.id,
            field_name=data.field_name,
            source_type=data.source_type,
            source_reference=data.source_reference,
            source_timestamp=now,
            verified_at=verified_at,
            confidence_score=data.confidence_score,
            verification_status=data.verification_status,
            extracted_value=data.proposed_value,
            metadata_={"notes": data.notes} if data.notes else {},
        )
    )
    ev = PolicyVerificationEvent(
        policy_id=policy.id,
        field_name=data.field_name,
        previous_value=None,
        proposed_value=data.proposed_value,
        accepted_value=data.proposed_value if data.verification_status == "verified" else None,
        source_type=data.source_type,
        source_reference=data.source_reference,
        event_type="User Confirmed" if data.verification_status == "verified" else "New Evidence",
        confirmed_at=verified_at,
        confirmed_by=str(person_id) if verified_at else None,
        verification_status=data.verification_status,
    )
    db.add(ev)
    await db.commit()
    await db.refresh(ev)
    return ev


def _policy_read_from(
    policy: InsurancePolicy,
    sources: list[PolicyDataSource],
    members: list[PolicyInsuredMember],
) -> InsurancePolicyRead:
    v_status, v_at, v_src = derive_policy_verification_summary(sources)
    base = InsurancePolicyRead.model_validate(policy)
    base.verification_status = v_status
    base.last_verified_at = v_at
    base.last_verified_source = v_src
    base.member_count = len(members)
    return base


async def to_policy_reads(
    db: AsyncSession, policies: list[InsurancePolicy]
) -> list[InsurancePolicyRead]:
    """Build reads for many policies with a constant number of queries.

    Provenance rows and members are loaded once for the whole page instead of
    once per policy — the old per-policy version was the N+1 that made the
    Insurance page slow as policy count grew.
    """
    if not policies:
        return []
    policy_ids = [p.id for p in policies]
    sources_by = await repo.list_data_sources_for_policies(db, policy_ids)
    members_by = await repo.list_members_for_policies(db, policy_ids)
    return [
        _policy_read_from(p, sources_by.get(p.id, []), members_by.get(p.id, []))
        for p in policies
    ]


async def to_policy_read(db: AsyncSession, policy: InsurancePolicy) -> InsurancePolicyRead:
    return (await to_policy_reads(db, [policy]))[0]


async def to_policy_detail(db: AsyncSession, policy: InsurancePolicy) -> InsurancePolicyDetail:
    # Load each relation exactly once; previously to_policy_read() also fetched
    # members + sources, so the detail view queried both twice.
    health = await repo.get_health_details(db, policy.id)
    life = await repo.get_life_details(db, policy.id)
    members = await repo.list_members(db, policy.id)
    sources = await repo.list_data_sources(db, policy.id)
    events = await repo.list_verification_events(db, policy.id)
    consolidated = consolidate_field_provenance(sources)
    summary = _policy_read_from(policy, sources, members)
    return InsurancePolicyDetail(
        **summary.model_dump(),
        health_details=health,  # type: ignore[arg-type]
        life_details=life,      # type: ignore[arg-type]
        members=members,        # type: ignore[arg-type]
        data_sources=sources,   # type: ignore[arg-type]
        verification_events=events,  # type: ignore[arg-type]
        consolidated_provenance=consolidated,
    )


async def build_dashboard(db: AsyncSession, person_id: UUID) -> InsuranceDashboard:
    policies = await repo.list_policies(db, person_id, limit=500)
    policy_ids = [p.id for p in policies]

    health_map: dict[UUID, HealthPolicyDetails] = {}
    life_map: dict[UUID, LifePolicyDetails] = {}
    if policy_ids:
        h_res = await db.execute(select(HealthPolicyDetails).where(HealthPolicyDetails.policy_id.in_(policy_ids)))
        health_map = {h.policy_id: h for h in h_res.scalars()}
        l_res = await db.execute(select(LifePolicyDetails).where(LifePolicyDetails.policy_id.in_(policy_ids)))
        life_map = {life_row.policy_id: life_row for life_row in l_res.scalars()}

    members = await repo.list_all_members_for_person(db, person_id)
    unique_members = {(m.person_name.strip().lower(), m.relationship) for m in members}

    total_health_cover = Decimal("0")
    total_life_cover = Decimal("0")
    annual_premium = Decimal("0")
    single_premium = Decimal("0")
    verified_ct = review_ct = unverified_ct = conflict_ct = 0

    # One batch load for every policy's provenance + members (was 2 queries per
    # policy), and reuse those same reads for the dashboard lists below.
    reads: list[InsurancePolicyRead] = await to_policy_reads(db, policies)

    for p, r in zip(policies, reads):
        if r.verification_status == "verified":
            verified_ct += 1
        elif r.verification_status == "review_due":
            review_ct += 1
        elif r.verification_status == "conflicting_data":
            conflict_ct += 1
        else:
            unverified_ct += 1

        if p.policy_status != "active":
            continue

        if p.policy_category == "health":
            total_health_cover += health_policy_cover(p, health_map.get(p.id))
        elif p.policy_category == "life":
            total_life_cover += life_policy_cover(p, life_map.get(p.id))

        if p.premium_amount is not None:
            if p.premium_frequency == "single":
                single_premium += Decimal(p.premium_amount)
            else:
                annual_premium += annualize_premium(Decimal(p.premium_amount), p.premium_frequency)

    today = date.today()
    horizon = today + timedelta(days=60)
    upcoming_premiums = sorted(
        [
            r for r in reads
            if r.policy_status == "active" and r.next_premium_date and r.next_premium_date <= horizon
        ],
        key=lambda r: r.next_premium_date or today,
    )
    upcoming_renewals = sorted(
        [
            r for r in reads
            if r.policy_status == "active" and r.expiry_date and r.expiry_date <= horizon
        ],
        key=lambda r: r.expiry_date or today,
    )

    return InsuranceDashboard(
        total_policies=len(policies),
        active_policies=sum(1 for p in policies if p.policy_status == "active"),
        total_health_cover=total_health_cover,
        total_life_cover=total_life_cover,
        annual_premium_commitment=annual_premium,
        single_premium_total=single_premium,
        covered_members_count=len(unique_members),
        verified_policies=verified_ct,
        review_due_policies=review_ct,
        unverified_policies=unverified_ct,
        conflicting_policies=conflict_ct,
        upcoming_premiums=upcoming_premiums,
        upcoming_renewals=upcoming_renewals,
    )
