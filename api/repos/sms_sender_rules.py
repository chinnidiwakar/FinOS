import uuid

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.sms_sender_rules import SmsSenderRule

# Default allowlist for every person (same seed as migration 0027). The Android
# client forwards NOTHING when GET /v1/ingest/sms/senders returns an empty list,
# so a person without rows would silently receive no SMS transactions at all.
DEFAULT_SMS_SENDER_RULES: list[tuple[str, str, str]] = [
    ("hdfcbk", "HDFC Bank", "bank"),
    ("axisbk", "Axis Bank", "bank"),
    ("icicibk", "ICICI Bank", "bank"),
    ("kotakb", "Kotak Mahindra Bank", "bank"),
    ("idbibk", "IDBI Bank", "bank"),
    ("pluxee", "Pluxee", "wallet"),
    ("juspay", "Amazon Pay", "wallet"),
    ("airbnk", "Airtel", "wallet"),
]


async def ensure_defaults(session: AsyncSession, person_id: uuid.UUID) -> None:
    """Insert the default sender rules for a person (existing rows are untouched)."""
    rows = [
        {
            "id": uuid.uuid4(),
            "person_id": person_id,
            "sender_pattern": pattern,
            "provider": provider,
            "kind": kind,
        }
        for pattern, provider, kind in DEFAULT_SMS_SENDER_RULES
    ]
    stmt = pg_insert(SmsSenderRule).values(rows).on_conflict_do_nothing()
    await session.execute(stmt)
    await session.commit()


async def ensure_defaults_if_empty(session: AsyncSession, person_id: uuid.UUID) -> None:
    """
    Self-heal accounts created after migration 0027 (it only seeded people who
    existed at the time). Only a person with ZERO rows gets defaults — someone
    who deactivated every rule still has rows, so their choice is preserved.
    """
    has_any = (
        await session.execute(
            select(exists().where(SmsSenderRule.person_id == person_id))
        )
    ).scalar()
    if not has_any:
        await ensure_defaults(session, person_id)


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
