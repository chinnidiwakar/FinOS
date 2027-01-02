import uuid
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import CategoryRule, RuleGroup, RuleRunLog


async def list_rules(session: AsyncSession, person_id: UUID) -> list[CategoryRule]:
    """This person's own rules (user-added or learned) + the global seed catalog,
    ordered by group position, rule position, then priority."""
    result = await session.execute(
        select(CategoryRule)
        .outerjoin(RuleGroup, RuleGroup.id == CategoryRule.group_id)
        .where(or_(CategoryRule.person_id == person_id, CategoryRule.person_id.is_(None)))
        .order_by(
            RuleGroup.position.asc().nullslast(),
            CategoryRule.position.asc(),
            CategoryRule.priority.desc(),
            CategoryRule.created_at.asc(),
        )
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
    """Apply provided fields. Explicit None clears nullable fields; callers pass
    only keys present in the request (`model_fields_set`)."""
    for k, v in kwargs.items():
        if hasattr(rule, k):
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
    the global seed catalog. Ordered by group position, rule position, then
    priority DESC with personal rules winning ties over global ones. Rules in
    a deactivated group are skipped.
    """
    result = await session.execute(
        select(CategoryRule)
        .outerjoin(RuleGroup, RuleGroup.id == CategoryRule.group_id)
        .where(
            CategoryRule.is_active,
            or_(CategoryRule.person_id == person_id, CategoryRule.person_id.is_(None)),
            or_(CategoryRule.group_id.is_(None), RuleGroup.is_active.is_(True)),
        )
        .order_by(
            RuleGroup.position.asc().nullslast(),
            CategoryRule.position.asc(),
            CategoryRule.priority.desc(),
            CategoryRule.person_id.isnot(None).desc(),
            CategoryRule.created_at.asc(),
        )
    )
    return list(result.scalars())


async def record_rule_hits(session: AsyncSession, rule_ids: list[UUID]) -> None:
    """Bump hit_count/last_matched_at for rules that matched in this pass."""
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


# ── Rule groups ───────────────────────────────────────────────────────────────

async def list_groups(session: AsyncSession, person_id: UUID) -> list[RuleGroup]:
    result = await session.execute(
        select(RuleGroup)
        .where(RuleGroup.person_id == person_id)
        .order_by(RuleGroup.position.asc(), RuleGroup.name.asc())
    )
    return list(result.scalars())


async def get_group(session: AsyncSession, person_id: UUID, group_id: UUID) -> RuleGroup | None:
    result = await session.execute(
        select(RuleGroup).where(RuleGroup.id == group_id, RuleGroup.person_id == person_id)
    )
    return result.scalar_one_or_none()


async def create_group(session: AsyncSession, person_id: UUID, name: str, position: int = 0) -> RuleGroup:
    group = RuleGroup(id=uuid.uuid4(), person_id=person_id, name=name, position=position)
    session.add(group)
    await session.commit()
    await session.refresh(group)
    return group


async def update_group(session: AsyncSession, group: RuleGroup, **kwargs) -> RuleGroup:
    for k, v in kwargs.items():
        if hasattr(group, k):
            setattr(group, k, v)
    await session.commit()
    await session.refresh(group)
    return group


async def delete_group(session: AsyncSession, group: RuleGroup) -> None:
    await session.delete(group)
    await session.commit()


# ── Run logs ──────────────────────────────────────────────────────────────────

async def list_run_logs(
    session: AsyncSession, person_id: UUID, *, rule_id: UUID | None = None, limit: int = 50
) -> list[RuleRunLog]:
    stmt = select(RuleRunLog).where(RuleRunLog.person_id == person_id)
    if rule_id is not None:
        stmt = stmt.where(RuleRunLog.rule_id == rule_id)
    else:
        stmt = stmt.where(RuleRunLog.rule_id.is_(None))
    stmt = stmt.order_by(RuleRunLog.started_at.desc()).limit(max(1, min(limit, 200)))
    return list((await session.execute(stmt)).scalars())
