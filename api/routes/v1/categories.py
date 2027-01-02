import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.transactions import CategoryRule, RuleRunLog, Transaction, TxnType, UserCategory
from api.repos.category_rules import (
    create_group,
    create_rule,
    delete_group,
    delete_rule,
    get_group,
    get_rule,
    list_groups,
    list_rules,
    list_run_logs,
    update_group,
    update_rule,
    get_active_rules_ordered,
)
from api.repos.transactions import list_used_categories
from api.schemas.categories import (
    ApplyResult,
    CategoryRuleCreate,
    CategoryRuleRead,
    CategoryRuleUpdate,
    CustomCategoryCreate,
    CustomCategoryRead,
    CustomCategoryUpdate,
    RuleGroupCreate,
    RuleGroupRead,
    RuleGroupUpdate,
    RuleHealthItem,
    RuleHealthResponse,
    RuleImportRequest,
    RuleImportResult,
    RulePreviewRequest,
    RulePreviewResult,
    RulePreviewSample,
    RuleReorderRequest,
    RuleRunRead,
    STANDARD_CATEGORIES,
)
from api.services import rules_engine
from api.services.categorization import apply_rules, run_categorization

router = APIRouter()


# ── Categories ────────────────────────────────────────────────────────────────

@router.get("/standard", response_model=list[str])
async def get_standard_categories():
    return STANDARD_CATEGORIES


@router.get("/used", response_model=list[str])
async def get_used_categories(db: DB, person_id: PersonID):
    return await list_used_categories(db, person_id)


@router.get("/custom", response_model=list[CustomCategoryRead])
async def list_custom_categories(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(UserCategory).where(UserCategory.person_id == person_id).order_by(UserCategory.name)
        )
    ).scalars().all()
    return list(rows)


@router.post("/custom", response_model=CustomCategoryRead, status_code=201)
async def create_custom_category(body: CustomCategoryCreate, db: DB, person_id: PersonID):
    from sqlalchemy import func
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Category name cannot be empty")
    existing = (
        await db.execute(
            select(UserCategory).where(
                UserCategory.person_id == person_id,
                func.lower(UserCategory.name) == name.lower(),
            )
        )
    ).scalar_one_or_none()
    if existing:
        return existing
    row = UserCategory(person_id=person_id, name=name)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


@router.patch("/custom/{category_id}", response_model=CustomCategoryRead)
async def rename_custom_category(
    category_id: UUID, body: CustomCategoryUpdate, db: DB, person_id: PersonID
):
    from sqlalchemy import update as sa_update
    from api.models.transactions import Transaction

    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Category name cannot be empty")
    row = (
        await db.execute(
            select(UserCategory).where(UserCategory.id == category_id, UserCategory.person_id == person_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    old_name = row.name
    row.name = name
    if old_name != name:
        await db.execute(
            sa_update(Transaction)
            .where(Transaction.person_id == person_id, Transaction.user_category == old_name)
            .values(user_category=name)
        )
    await db.commit()
    await db.refresh(row)
    return row


@router.delete("/custom/{category_id}", status_code=204)
async def delete_custom_category(category_id: UUID, db: DB, person_id: PersonID):
    row = (
        await db.execute(
            select(UserCategory).where(UserCategory.id == category_id, UserCategory.person_id == person_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    await db.delete(row)
    await db.commit()


# ── Rules (v2) ────────────────────────────────────────────────────────────────

def _check_owned(rule, person_id: UUID) -> None:
    if rule.person_id is not None and rule.person_id != person_id:
        raise HTTPException(status_code=404, detail="Rule not found")


def _legacy_conditions_dict(fields: dict) -> dict:
    """Build a condition tree from the legacy flat fields."""
    holder = SimpleNamespace(**fields)
    return rules_engine.legacy_conditions(holder)


def _default_actions(fields: dict) -> list[dict]:
    category = fields.get("category") or ""
    if not category:
        return []
    return [
        {"type": "set_category", "category": category, "subcategory": fields.get("subcategory")}
    ]


@router.get("/rules", response_model=list[CategoryRuleRead])
async def get_rules(db: DB, person_id: PersonID):
    return await list_rules(db, person_id)


@router.post("/rules", response_model=CategoryRuleRead, status_code=201)
async def post_rule(body: CategoryRuleCreate, db: DB, person_id: PersonID):
    fields = body.model_dump(
        exclude={"conditions", "actions"},
    )
    conditions = body.conditions.model_dump(mode="json") if body.conditions else _legacy_conditions_dict(fields)
    actions = (
        [a.model_dump(mode="json") for a in body.actions]
        if body.actions is not None
        else _default_actions(fields)
    )
    category = body.category or next(
        (a.get("category") for a in actions if a.get("type") == "set_category" and a.get("category")),
        "",
    )
    fields["category"] = category
    fields["conditions"] = conditions
    fields["actions"] = actions
    rule = await create_rule(db, person_id=person_id, source="user", **fields)
    await apply_rules(db, person_id, trigger="rule_change")
    return rule


@router.patch("/rules/{rule_id}", response_model=CategoryRuleRead)
async def patch_rule(rule_id: UUID, body: CategoryRuleUpdate, db: DB, person_id: PersonID):
    rule = await get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    _check_owned(rule, person_id)

    updates = {}
    for field_name in body.model_fields_set:
        value = getattr(body, field_name)
        if field_name == "conditions":
            updates["conditions"] = value.model_dump(mode="json") if value is not None else None
        elif field_name == "actions":
            updates["actions"] = [a.model_dump(mode="json") for a in value] if value is not None else None
        elif field_name == "group_id":
            updates["group_id"] = value
        else:
            updates[field_name] = value

    eff_type = updates.get("pattern_type", rule.pattern_type)
    eff_pat = updates.get("pattern", rule.pattern)
    if eff_type == "regex" and eff_pat:
        try:
            re.compile(eff_pat)
        except re.error as e:
            raise HTTPException(status_code=422, detail=f"Invalid regex pattern: {e}")

    if "category" in updates and updates["category"] is None:
        if updates.get("actions"):
            derived = next(
                (a.get("category") for a in updates["actions"] if a.get("type") == "set_category"),
                None,
            )
            updates["category"] = derived or ""
        else:
            updates["category"] = ""

    updated = await update_rule(db, rule, **updates)
    await apply_rules(db, person_id, trigger="rule_change")
    return updated


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule_endpoint(rule_id: UUID, db: DB, person_id: PersonID):
    rule = await get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    _check_owned(rule, person_id)
    await delete_rule(db, rule)


@router.put("/rules/reorder")
async def reorder_rules(body: RuleReorderRequest, db: DB, person_id: PersonID):
    for item in body.items:
        rule = await get_rule(db, item.id)
        if rule is None:
            continue
        _check_owned(rule, person_id)
        if "group_id" in item.model_fields_set:
            if item.group_id is not None:
                group = await get_group(db, person_id, item.group_id)
                if group is None:
                    raise HTTPException(status_code=404, detail="Rule group not found")
            rule.group_id = item.group_id
        if item.position is not None:
            rule.position = item.position
    await db.commit()
    return await list_rules(db, person_id)


# ── Rule groups ───────────────────────────────────────────────────────────────

@router.get("/rule-groups", response_model=list[RuleGroupRead])
async def get_rule_groups(db: DB, person_id: PersonID):
    return await list_groups(db, person_id)


@router.post("/rule-groups", response_model=RuleGroupRead, status_code=201)
async def post_rule_group(body: RuleGroupCreate, db: DB, person_id: PersonID):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Group name cannot be empty")
    existing = next(
        (g for g in await list_groups(db, person_id) if g.name.lower() == name.lower()), None
    )
    if existing:
        return existing
    return await create_group(db, person_id, name, body.position)


@router.patch("/rule-groups/{group_id}", response_model=RuleGroupRead)
async def patch_rule_group(group_id: UUID, body: RuleGroupUpdate, db: DB, person_id: PersonID):
    group = await get_group(db, person_id, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Rule group not found")
    updates = {k: getattr(body, k) for k in body.model_fields_set}
    if "name" in updates and updates["name"] is not None:
        updates["name"] = updates["name"].strip()
    return await update_group(db, group, **updates)


@router.delete("/rule-groups/{group_id}", status_code=204)
async def delete_rule_group(group_id: UUID, db: DB, person_id: PersonID):
    group = await get_group(db, person_id, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Rule group not found")
    await delete_group(db, group)


# ── Preview (simulates the ordered rule set) ──────────────────────────────────

def _draft_from_preview(body: RulePreviewRequest, existing: CategoryRule | None):
    if existing is not None:
        fields = {
            "pattern": body.pattern if body.pattern else existing.pattern,
            "pattern_type": (
                body.pattern_type if body.pattern or body.pattern_type != "contains" else existing.pattern_type
            ),
            "merchant_clean": body.merchant_clean if body.merchant_clean is not None else existing.merchant_clean,
            "amount_min": body.amount_min if body.amount_min is not None else existing.amount_min,
            "amount_max": body.amount_max if body.amount_max is not None else existing.amount_max,
            "amount_exact": body.amount_exact if body.amount_exact is not None else existing.amount_exact,
            "category": body.category if body.category is not None else existing.category,
            "subcategory": body.subcategory if body.subcategory is not None else existing.subcategory,
        }
        conditions = (
            body.conditions.model_dump(mode="json")
            if body.conditions is not None
            else existing.conditions
            or _legacy_conditions_dict(fields)
        )
        actions = (
            [a.model_dump(mode="json") for a in body.actions]
            if body.actions is not None
            else (existing.actions or rules_engine.rule_actions(existing))
        )
        priority = body.priority if body.priority else existing.priority
        label = existing.label or existing.category or existing.pattern
        rule_id = existing.id
        person_id = existing.person_id
    else:
        fields = {
            "pattern": body.pattern,
            "pattern_type": body.pattern_type,
            "merchant_clean": body.merchant_clean,
            "amount_min": body.amount_min,
            "amount_max": body.amount_max,
            "amount_exact": body.amount_exact,
            "category": body.category,
            "subcategory": body.subcategory,
        }
        conditions = (
            body.conditions.model_dump(mode="json") if body.conditions is not None else _legacy_conditions_dict(fields)
        )
        actions = (
            [a.model_dump(mode="json") for a in body.actions]
            if body.actions is not None
            else _default_actions(fields)
        )
        priority = body.priority
        label = body.category or body.pattern or "New rule"
        rule_id = None
        person_id = None
    return SimpleNamespace(
        id=rule_id,
        person_id=person_id,
        pattern=fields["pattern"],
        pattern_type=fields["pattern_type"],
        merchant_clean=fields["merchant_clean"],
        amount_min=fields["amount_min"],
        amount_max=fields["amount_max"],
        amount_exact=fields["amount_exact"],
        category=fields["category"] or "",
        subcategory=fields["subcategory"],
        priority=priority,
        position=body.position,
        conditions=conditions,
        actions=actions,
        label=label,
        _is_draft=True,
    )


class _PreviewCopy:
    """Shallow in-memory copy used to simulate actions without touching the ORM row."""

    def __init__(self, txn: Transaction):
        self.category = txn.category
        self.subcategory = txn.subcategory
        self.user_category = txn.user_category
        self.needs_review = txn.needs_review
        self.merchant_clean = txn.merchant_clean
        self.notes = txn.notes
        self.txn_type = txn.txn_type
        self.amount = txn.amount


@router.post("/rules/preview", response_model=RulePreviewResult)
async def preview_rule(body: RulePreviewRequest, db: DB, person_id: PersonID):
    """Dry-run a draft rule (or an edit of an existing rule) against this
    person's transactions, simulating the full ordered rule set."""
    existing = await get_rule(db, body.rule_id) if body.rule_id else None
    if body.rule_id and existing is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    if existing is not None:
        _check_owned(existing, person_id)

    fields_draft = _draft_from_preview(body, existing)
    if not (fields_draft.conditions or {}).get("children") and not body.pattern.strip() and all(
        bound is None for bound in (body.amount_min, body.amount_max, body.amount_exact)
    ) and body.conditions is None:
        return RulePreviewResult(match_count=0, samples=[])

    active = [r for r in await get_active_rules_ordered(db, person_id) if not (existing and r.id == existing.id)]
    ordered: list = list(active)
    insert_at = len(ordered)
    for i, r in enumerate(ordered):
        if r.priority < fields_draft.priority or (
            r.priority == fields_draft.priority and r.person_id is None
        ):
            insert_at = i
            break
    ordered.insert(insert_at, fields_draft)

    txns = list(
        (await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .order_by(Transaction.txn_date.desc())
        )).scalars()
    )
    tags_map = await rules_engine.load_txn_tags_map(db, person_id, [t.id for t in txns])

    matched_total = 0
    samples: list[RulePreviewSample] = []
    lim = max(1, min(body.limit, 50))
    for txn in txns:
        if txn.nature is not None:
            continue
        tag_set = tags_map.get(txn.id, set())
        is_refund = txn.txn_type == TxnType.refund
        winner = None
        for rule in ordered:
            cat = rules_engine.rule_effective_category(rule)
            if is_refund and cat and cat not in ("Transfer", "Credit Card Payment", "Loan Payment", "Investments", "Refund"):
                continue
            if rules_engine.rule_matches(rule, txn, tag_set):
                winner = rule
                break
        if winner is not fields_draft:
            continue
        matched_total += 1
        if len(samples) >= lim:
            continue
        copy_txn = _PreviewCopy(txn)
        actions = fields_draft.actions or []
        rules_engine.apply_actions_sync(copy_txn, actions, pending=None)
        from api.schemas.transactions import resolve_txn_type
        result_type = resolve_txn_type(copy_txn.user_category or copy_txn.category, copy_txn.txn_type)
        result_tags: list[str] = []
        for action in actions:
            if str(action.get("type")) in {"add_tags", "set_tags"}:
                result_tags.extend(str(t) for t in (action.get("tags") or []))
        samples.append(
            RulePreviewSample(
                id=txn.id,
                txn_date=str(txn.txn_date),
                description_raw=txn.description_raw,
                merchant_clean=txn.merchant_clean,
                amount=str(txn.amount),
                current_category=txn.user_category or txn.category,
                result_category=copy_txn.user_category or copy_txn.category,
                result_merchant=copy_txn.merchant_clean,
                result_notes=copy_txn.notes,
                result_txn_type=getattr(result_type, "value", result_type),
                result_tags=result_tags or None,
                winning_rule_id=fields_draft.id,
                winning_rule_label=fields_draft.label,
            )
        )
    return RulePreviewResult(match_count=matched_total, samples=samples)


# ── Runs, health, import/export ───────────────────────────────────────────────

@router.get("/rules/runs", response_model=list[RuleRunRead])
async def get_rule_runs(db: DB, person_id: PersonID, rule_id: UUID | None = None, limit: int = 50):
    return await list_run_logs(db, person_id, rule_id=rule_id, limit=limit)


@router.get("/rules/{rule_id}/runs", response_model=list[RuleRunRead])
async def get_single_rule_runs(rule_id: UUID, db: DB, person_id: PersonID, limit: int = 50):
    rule = await get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    _check_owned(rule, person_id)
    return await list_run_logs(db, person_id, rule_id=rule_id, limit=limit)


@router.get("/rules/health", response_model=RuleHealthResponse)
async def get_rules_health(db: DB, person_id: PersonID):
    rules = await list_rules(db, person_id)
    active = [r for r in rules if r.is_active]
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    never_matched: list[RuleHealthItem] = []
    similar: list[RuleHealthItem] = []
    seen_signatures: dict[str, UUID] = {}
    for r in active:
        created = r.created_at
        if created is not None and created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if r.hit_count == 0 and created is not None and created < cutoff:
            never_matched.append(
                RuleHealthItem(
                    id=r.id, label=r.label, category=r.category, source=r.source,
                    is_active=r.is_active, hit_count=r.hit_count,
                    last_matched_at=r.last_matched_at, reason="never_matched",
                )
            )
        sig = rules_engine.rule_signature(r)
        if sig in seen_signatures:
            similar.append(
                RuleHealthItem(
                    id=r.id, label=r.label, category=r.category, source=r.source,
                    is_active=r.is_active, hit_count=r.hit_count,
                    last_matched_at=r.last_matched_at,
                    reason=f"similar:{seen_signatures[sig]}",
                )
            )
        else:
            seen_signatures[sig] = r.id

    err_rows = (
        await db.execute(
            select(RuleRunLog)
            .where(RuleRunLog.person_id == person_id, RuleRunLog.error.isnot(None))
            .order_by(RuleRunLog.started_at.desc())
            .limit(20)
        )
    ).scalars().all()
    rules_by_id = {r.id: r for r in rules}
    recent_errors: list[RuleHealthItem] = []
    seen_err_ids: set[UUID] = set()
    for log in err_rows:
        rule = rules_by_id.get(log.rule_id) if log.rule_id else None
        if rule is None or rule.id in seen_err_ids:
            continue
        seen_err_ids.add(rule.id)
        recent_errors.append(
            RuleHealthItem(
                id=rule.id, label=rule.label, category=rule.category, source=rule.source,
                is_active=rule.is_active, hit_count=rule.hit_count,
                last_matched_at=rule.last_matched_at, reason="recent_error",
            )
        )
    return RuleHealthResponse(
        never_matched=never_matched,
        recent_errors=recent_errors,
        similar=similar,
    )


@router.get("/rules/export", response_model=list[CategoryRuleRead])
async def export_rules(db: DB, person_id: PersonID):
    """Export this person's own rules (not the shared seed catalog) as JSON."""
    rules = [r for r in await list_rules(db, person_id) if r.person_id == person_id]
    return rules


@router.post("/rules/import", response_model=RuleImportResult)
async def import_rules(body: RuleImportRequest, db: DB, person_id: PersonID, dry_run: bool = False):
    existing = [r for r in await list_rules(db, person_id) if r.person_id == person_id]
    existing_sigs = {rules_engine.rule_signature(r) for r in existing}
    to_create: list[CategoryRuleCreate] = []
    skipped = 0
    for candidate in body.rules:
        fields = candidate.model_dump(exclude={"conditions", "actions"})
        conds = candidate.conditions.model_dump(mode="json") if candidate.conditions else _legacy_conditions_dict(fields)
        actions = (
            [a.model_dump(mode="json") for a in candidate.actions]
            if candidate.actions is not None
            else _default_actions(fields)
        )
        sig = rules_engine.canonical_signature(conds, actions)
        if sig in existing_sigs:
            skipped += 1
            continue
        existing_sigs.add(sig)
        to_create.append(candidate)

    is_dry = dry_run or body.dry_run
    if is_dry:
        return RuleImportResult(
            dry_run=True, would_create=len(to_create), created=0, skipped_duplicates=skipped
        )

    for candidate in to_create:
        fields = candidate.model_dump(exclude={"conditions", "actions"})
        conds = candidate.conditions.model_dump(mode="json") if candidate.conditions else _legacy_conditions_dict(fields)
        actions = (
            [a.model_dump(mode="json") for a in candidate.actions]
            if candidate.actions is not None
            else _default_actions(fields)
        )
        fields["conditions"] = conds
        fields["actions"] = actions
        fields["category"] = candidate.category or next(
            (a.get("category") for a in actions if a.get("type") == "set_category" and a.get("category")),
            "",
        )
        await create_rule(db, person_id=person_id, source="user", **fields)
    if to_create:
        await apply_rules(db, person_id, trigger="rule_change")
    return RuleImportResult(
        dry_run=False, would_create=len(to_create), created=len(to_create), skipped_duplicates=skipped
    )


@router.post("/apply", response_model=ApplyResult)
async def apply_categorization(
    db: DB,
    person_id: PersonID,
    use_llm: bool = True,
    from_date: date | None = None,
    to_date: date | None = None,
):
    if from_date or to_date:
        updated = await apply_rules(db, person_id, from_date=from_date, to_date=to_date)
        return ApplyResult(rules_applied=updated, llm_applied=0, total_updated=updated)
    result = await run_categorization(db, person_id, use_llm=use_llm)
    return ApplyResult(**result)
