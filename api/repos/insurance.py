"""Repository for Insurance & Policies CRUD, member management, and provenance."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.crypto import encrypt
from api.models.insurance import (
    HealthPolicyDetails,
    InsurancePolicy,
    LifePolicyDetails,
    PolicyDataSource,
    PolicyInsuredMember,
    PolicyVerificationEvent,
)

logger = logging.getLogger(__name__)


def mask_policy_number(raw: str | None) -> str | None:
    """Return a masked display string like '••••1234' without exposing the full number."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if len(cleaned) <= 4:
        return "•" * len(cleaned)
    return f"••••{cleaned[-4:]}"


def encrypt_policy_number(raw: str | None) -> str | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        return encrypt(cleaned)
    except RuntimeError:
        logger.warning("insurance: ENCRYPTION_KEY unset — storing masked policy number only")
        return None


async def list_policies(
    db: AsyncSession,
    person_id: UUID,
    *,
    policy_category: str | None = None,
    policy_type: str | None = None,
    policy_status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[InsurancePolicy]:
    stmt = (
        select(InsurancePolicy)
        .where(InsurancePolicy.person_id == person_id, InsurancePolicy.is_deleted.is_(False))
        .order_by(InsurancePolicy.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if policy_category:
        stmt = stmt.where(InsurancePolicy.policy_category == policy_category)
    if policy_type:
        stmt = stmt.where(InsurancePolicy.policy_type == policy_type)
    if policy_status:
        stmt = stmt.where(InsurancePolicy.policy_status == policy_status)
    res = await db.execute(stmt)
    return list(res.scalars())


async def get_policy(db: AsyncSession, person_id: UUID, policy_id: UUID) -> InsurancePolicy | None:
    res = await db.execute(
        select(InsurancePolicy).where(
            InsurancePolicy.id == policy_id,
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.is_deleted.is_(False),
        )
    )
    return res.scalar_one_or_none()


async def get_health_details(db: AsyncSession, policy_id: UUID) -> HealthPolicyDetails | None:
    res = await db.execute(select(HealthPolicyDetails).where(HealthPolicyDetails.policy_id == policy_id))
    return res.scalar_one_or_none()


async def get_life_details(db: AsyncSession, policy_id: UUID) -> LifePolicyDetails | None:
    res = await db.execute(select(LifePolicyDetails).where(LifePolicyDetails.policy_id == policy_id))
    return res.scalar_one_or_none()


async def list_members(db: AsyncSession, policy_id: UUID) -> list[PolicyInsuredMember]:
    res = await db.execute(
        select(PolicyInsuredMember).where(PolicyInsuredMember.policy_id == policy_id)
    )
    return list(res.scalars())


async def list_all_members_for_person(db: AsyncSession, person_id: UUID) -> list[PolicyInsuredMember]:
    res = await db.execute(
        select(PolicyInsuredMember)
        .join(InsurancePolicy, InsurancePolicy.id == PolicyInsuredMember.policy_id)
        .where(InsurancePolicy.person_id == person_id, InsurancePolicy.is_deleted.is_(False))
    )
    return list(res.scalars())


async def list_data_sources(db: AsyncSession, policy_id: UUID) -> list[PolicyDataSource]:
    res = await db.execute(
        select(PolicyDataSource)
        .where(PolicyDataSource.policy_id == policy_id)
        .order_by(PolicyDataSource.field_name, PolicyDataSource.source_timestamp.desc())
    )
    return list(res.scalars())


async def list_data_sources_for_policies(
    db: AsyncSession, policy_ids: list[UUID]
) -> dict[UUID, list[PolicyDataSource]]:
    """Batch form of list_data_sources — one query for every policy on a page.

    The list/dashboard endpoints used to call list_data_sources once per policy
    (N+1), which made the Insurance page slow in proportion to policy count.
    """
    if not policy_ids:
        return {}
    res = await db.execute(
        select(PolicyDataSource)
        .where(PolicyDataSource.policy_id.in_(policy_ids))
        .order_by(
            PolicyDataSource.policy_id,
            PolicyDataSource.field_name,
            PolicyDataSource.source_timestamp.desc(),
        )
    )
    grouped: dict[UUID, list[PolicyDataSource]] = {}
    for row in res.scalars():
        grouped.setdefault(row.policy_id, []).append(row)
    return grouped


async def list_members_for_policies(
    db: AsyncSession, policy_ids: list[UUID]
) -> dict[UUID, list[PolicyInsuredMember]]:
    """Batch form of list_members (see list_data_sources_for_policies)."""
    if not policy_ids:
        return {}
    res = await db.execute(
        select(PolicyInsuredMember)
        .where(PolicyInsuredMember.policy_id.in_(policy_ids))
        .order_by(PolicyInsuredMember.policy_id)
    )
    grouped: dict[UUID, list[PolicyInsuredMember]] = {}
    for row in res.scalars():
        grouped.setdefault(row.policy_id, []).append(row)
    return grouped


async def list_verification_events(db: AsyncSession, policy_id: UUID) -> list[PolicyVerificationEvent]:
    res = await db.execute(
        select(PolicyVerificationEvent)
        .where(PolicyVerificationEvent.policy_id == policy_id)
        .order_by(PolicyVerificationEvent.detected_at.desc())
    )
    return list(res.scalars())


async def add_member(
    db: AsyncSession,
    policy_id: UUID,
    **kwargs,
) -> PolicyInsuredMember:
    member = PolicyInsuredMember(policy_id=policy_id, **kwargs)
    db.add(member)
    await db.flush()
    return member


async def delete_member(db: AsyncSession, policy_id: UUID, member_id: UUID) -> bool:
    res = await db.execute(
        select(PolicyInsuredMember).where(
            PolicyInsuredMember.id == member_id,
            PolicyInsuredMember.policy_id == policy_id,
        )
    )
    member = res.scalar_one_or_none()
    if member is None:
        return False
    await db.delete(member)
    await db.flush()
    return True
