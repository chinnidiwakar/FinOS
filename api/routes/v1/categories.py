from fastapi import APIRouter, HTTPException
from uuid import UUID

from api.core.deps import DB, PersonID
from api.repos.category_rules import (
    create_rule, delete_rule, get_rule, list_rules, update_rule,
)
from api.repos.transactions import list_used_categories
from api.schemas.categories import (
    ApplyResult, CategoryRuleCreate, CategoryRuleRead, CategoryRuleUpdate,
    RulePreviewRequest, RulePreviewResult, RulePreviewSample, STANDARD_CATEGORIES,
)
from api.services.categorization import rule_covers, run_categorization

router = APIRouter()


@router.get("/standard", response_model=list[str])
async def get_standard_categories():
    """Return the built-in list of categories (used by UI dropdowns)."""
    return STANDARD_CATEGORIES


@router.get("/used", response_model=list[str])
async def get_used_categories(db: DB, person_id: PersonID):
    """Return distinct categories the user has previously assigned."""
    return await list_used_categories(db, person_id)


@router.get("/rules", response_model=list[CategoryRuleRead])
async def get_rules(db: DB, person_id: PersonID):
    return await list_rules(db, person_id)


@router.post("/rules", response_model=CategoryRuleRead, status_code=201)
async def post_rule(body: CategoryRuleCreate, db: DB, person_id: PersonID):
    return await create_rule(db, person_id=person_id, source="user", **body.model_dump())


def _check_owned(rule, person_id: UUID) -> None:
    """A person may edit/delete the global seed catalog or their own personal
    rules, but never another person's personal/learned rule."""
    if rule.person_id is not None and rule.person_id != person_id:
        raise HTTPException(status_code=404, detail="Rule not found")


@router.patch("/rules/{rule_id}", response_model=CategoryRuleRead)
async def patch_rule(rule_id: UUID, body: CategoryRuleUpdate, db: DB, person_id: PersonID):
    import re
    rule = await get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    _check_owned(rule, person_id)
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    eff_type = updates.get("pattern_type", rule.pattern_type)
    eff_pat = updates.get("pattern", rule.pattern)
    if eff_type == "regex":
        try:
            re.compile(eff_pat)
        except re.error as e:
            raise HTTPException(status_code=422, detail=f"Invalid regex pattern: {e}")
    return await update_rule(db, rule, **updates)


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule_endpoint(rule_id: UUID, db: DB, person_id: PersonID):
    rule = await get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    _check_owned(rule, person_id)
    await delete_rule(db, rule)


@router.post("/rules/preview", response_model=RulePreviewResult)
async def preview_rule(body: RulePreviewRequest, db: DB, person_id: PersonID):
    """Dry-run a candidate category rule against this person's transactions."""
    from types import SimpleNamespace
    from sqlalchemy import select
    from api.models.transactions import Transaction

    pattern = body.pattern.strip()
    if not pattern:
        return RulePreviewResult(match_count=0, samples=[])

    fake_rule = SimpleNamespace(
        id=None,
        pattern=pattern,
        pattern_type=body.pattern_type,
        merchant_clean=body.merchant_clean.strip() if body.merchant_clean else None,
    )
    txns = (
        await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .order_by(Transaction.txn_date.desc())
        )
    ).scalars().all()

    matched: list[Transaction] = []
    for t in txns:
        target = " ".join(filter(None, [t.merchant_clean, t.description_raw]))
        if rule_covers(fake_rule, target):
            matched.append(t)

    lim = max(1, min(body.limit, 50))
    samples = [
        RulePreviewSample(
            id=t.id,
            txn_date=str(t.txn_date),
            description_raw=t.description_raw,
            merchant_clean=t.merchant_clean,
            amount=str(t.amount),
            current_category=t.user_category or t.category,
        )
        for t in matched[:lim]
    ]
    return RulePreviewResult(match_count=len(matched), samples=samples)


@router.post("/apply", response_model=ApplyResult)
async def apply_categorization(db: DB, person_id: PersonID, use_llm: bool = True):
    """Manually trigger categorization for all transactions. Safe to call anytime."""
    result = await run_categorization(db, person_id, use_llm=use_llm)
    return ApplyResult(**result)
