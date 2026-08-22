import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.sms_sender_rules import SmsSenderRule


async def list_for_person(session: AsyncSession, person_id: uuid.UUID) -> list[SmsSenderRule]:
    result = await session.execute(
        select(SmsSenderRule)
        .where(SmsSenderRule.person_id == person_id)
        .order_by(SmsSenderRule.kind, SmsSenderRule.sender_pattern)
    )
    return list(result.scalars())


async def list_active_for_person(session: AsyncSession, person_id: uuid.UUID) -> list[SmsSenderRule]:
    result = await session.execute(
        select(SmsSenderRule).where(
            SmsSenderRule.person_id == person_id,
            SmsSenderRule.is_active.is_(True),
        )
    )
    return list(result.scalars())


async def create(
    session: AsyncSession, person_id: uuid.UUID, sender_pattern: str, provider: str, kind: str,
) -> SmsSenderRule:
    rule = SmsSenderRule(
        id=uuid.uuid4(), person_id=person_id,
        sender_pattern=sender_pattern.strip().lower(), provider=provider, kind=kind,
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


async def set_active(
    session: AsyncSession, person_id: uuid.UUID, rule_id: uuid.UUID, is_active: bool,
) -> SmsSenderRule | None:
    result = await session.execute(
        select(SmsSenderRule).where(SmsSenderRule.id == rule_id, SmsSenderRule.person_id == person_id)
    )
    rule = result.scalar_one_or_none()
    if rule is None:
        return None
    rule.is_active = is_active
    await session.commit()
    await session.refresh(rule)
    return rule


async def delete(session: AsyncSession, person_id: uuid.UUID, rule_id: uuid.UUID) -> bool:
    result = await session.execute(
        select(SmsSenderRule).where(SmsSenderRule.id == rule_id, SmsSenderRule.person_id == person_id)
    )
    rule = result.scalar_one_or_none()
    if rule is None:
        return False
    await session.delete(rule)
    await session.commit()
    return True
