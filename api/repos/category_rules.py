import uuid
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import CategoryRule


async def list_rules(session: AsyncSession, person_id: UUID) -> list[CategoryRule]:
    """This person's own rules (user-added or learned) + the global seed catalog."""
    result = await session.execute(
        select(CategoryRule)
        .where(or_(CategoryRule.person_id == person_id, CategoryRule.person_id.is_(None)))
        .order_by(CategoryRule.priority.desc(), CategoryRule.category)
    )
    return list(result.scalars())


async def get_rule(session: AsyncSession, rule_id: UUID) -> CategoryRule | None:
    result = await session.execute(select(CategoryRule).where(CategoryRule.id == rule_id))
    return result.scalar_one_or_none()


async def create_rule(session: AsyncSession, **kwargs) -> CategoryRule:
    rule = CategoryRule(id=uuid.uuid4(), **kwargs)
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


async def update_rule(session: AsyncSession, rule: CategoryRule, **kwargs) -> CategoryRule:
    for k, v in kwargs.items():
        if v is not None:
            setattr(rule, k, v)
    await session.commit()
    await session.refresh(rule)
    return rule


async def delete_rule(session: AsyncSession, rule: CategoryRule) -> None:
    await session.delete(rule)
    await session.commit()


async def get_active_rules_ordered(session: AsyncSession, person_id: UUID) -> list[CategoryRule]:
    """
    Active rules for this person: their own (user-added/learned) rules plus
    the global seed catalog, highest priority first. At equal priority a
    personal rule wins over a global one — a person's own correction-derived
    rule should never be shadowed by a seed rule with the same priority.
    Used by the rule engine (apply_rules / apply_rules_to_txn).
    """
    result = await session.execute(
        select(CategoryRule)
        .where(
            CategoryRule.is_active,
            or_(CategoryRule.person_id == person_id, CategoryRule.person_id.is_(None)),
        )
        .order_by(
            CategoryRule.priority.desc(),
            CategoryRule.person_id.isnot(None).desc(),
        )
    )
    return list(result.scalars())


async def record_rule_hits(session: AsyncSession, rule_ids: list[UUID]) -> None:
    """Bump hit_count/last_matched_at for rules that matched in this pass.

    `rule_ids` may contain the same id more than once (once per transaction
    it matched) — hit_count increments by however many times each id appears.
    """
    if not rule_ids:
        return
    counts: dict[UUID, int] = {}
    for rid in rule_ids:
        counts[rid] = counts.get(rid, 0) + 1
    now = datetime.now(timezone.utc)
    result = await session.execute(select(CategoryRule).where(CategoryRule.id.in_(counts.keys())))
    for rule in result.scalars():
        rule.hit_count += counts[rule.id]
        rule.last_matched_at = now
