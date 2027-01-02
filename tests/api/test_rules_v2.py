"""Rules engine v2: structured conditions, actions, groups, runs, preview, import/export."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.planning import Tag, TransactionTag
from api.models.transactions import CategoryRule, Transaction, TransactionSplit, TxnType
from api.routes.v1.categories import (
    get_rules_health,
    get_rule_runs,
    import_rules,
    patch_rule,
    patch_rule_group,
    post_rule,
    post_rule_group,
    preview_rule,
    delete_rule_group,
    reorder_rules,
    export_rules,
)
from api.schemas.categories import (
    CategoryRuleCreate,
    CategoryRuleUpdate,
    RuleAction,
    RuleCondition,
    RuleConditionGroup,
    RuleGroupCreate,
    RuleGroupUpdate,
    RuleImportRequest,
    RulePreviewRequest,
    RuleReorderItem,
    RuleReorderRequest,
)
from api.services.categorization import apply_rules, apply_rules_to_txn, rule_covers

pytestmark = pytest.mark.asyncio


async def _setup(db_session):
    person = Person(id=uuid.uuid4(), name="Rule User")
    db_session.add(person)
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "1234"},
    )
    db_session.add(savings)
    await db_session.commit()
    return person, savings


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), person_id=person.id, account_id=holding.id,
        txn_date=date(2026, 12, 1), amount=Decimal("-200.00"),
        txn_type=TxnType.standard, description_raw="UPI SWIGGY ORDER",
        source="manual", source_row_hash=uuid.uuid4().hex,
    )
    base.update(kw)
    return Transaction(**base)


async def test_structured_nested_conditions_match(db_session):
    person, savings = await _setup(db_session)
    conds = RuleConditionGroup(
        op="and",
        children=[
            RuleCondition(field="txn_type", operator="eq", value="standard"),
            RuleConditionGroup(
                op="or",
                children=[
                    RuleCondition(field="description", operator="contains", value="swiggy"),
                    RuleCondition(field="amount", operator="between", value=[100, 500]),
                ],
            ),
        ],
    )
    rule = await post_rule(
        CategoryRuleCreate(
            category="Food & Dining",
            conditions=conds,
            actions=[RuleAction(type="set_category", category="Food & Dining")],
        ),
        db_session, person.id,
    )
    assert rule.conditions is not None
    assert rule.actions and rule.actions[0]["type"] == "set_category"

    txn = _txn(person, savings, description_raw="UPI SWIGGY ORDER", amount=Decimal("-200.00"))
    other = _txn(person, savings, description_raw="UPI RANDOM SHOP", amount=Decimal("-2000.00"))
    db_session.add_all([txn, other])
    await db_session.commit()
    await apply_rules(db_session, person.id)
    await db_session.refresh(txn)
    await db_session.refresh(other)
    assert txn.category == "Food & Dining"
    assert other.category is None


async def test_rule_actions_merchant_notes_tags_transfer_and_split(db_session):
    person, savings = await _setup(db_session)
    tag = Tag(id=uuid.uuid4(), person_id=person.id, name="trip", color="#3b82f6")
    db_session.add(tag)
    await db_session.commit()

    await post_rule(
        CategoryRuleCreate(
            label="Swiggy special",
            conditions=RuleConditionGroup(
                children=[RuleCondition(field="text", operator="contains", value="swiggy")]
            ),
            actions=[
                RuleAction(type="set_category", category="Food & Dining"),
                RuleAction(type="set_merchant", merchant="Swiggy"),
                RuleAction(type="append_notes", notes="ordered via app"),
                RuleAction(type="add_tags", tags=["food-delivery"], tag_ids=[tag.id]),
            ],
        ),
        db_session, person.id,
    )
    txn = _txn(person, savings, description_raw="UPI SWIGGY ORDER", amount=Decimal("-450.00"))
    db_session.add(txn)
    await db_session.commit()
    changed = await apply_rules_to_txn(db_session, txn.id, person.id)
    assert changed is True
    await db_session.refresh(txn)
    assert txn.category == "Food & Dining"
    assert txn.merchant_clean == "Swiggy"
    assert "ordered via app" in (txn.notes or "")
    tag_rows = (await db_session.execute(
        TransactionTag.__table__.select().where(TransactionTag.transaction_id == txn.id)
    )).all()
    assert len(tag_rows) == 2  # existing tag id + auto-created food-delivery

    # mark_transfer + split actions
    await post_rule(
        CategoryRuleCreate(
            label="Self transfer",
            conditions=RuleConditionGroup(
                children=[RuleCondition(field="description", operator="contains", value="self transfer")]
            ),
            actions=[
                RuleAction(type="mark_transfer", kind="investment"),
                RuleAction(
                    type="split",
                    allocations=[
                        {"category": "Investments", "amount": "300.00"},
                        {"category": "Banking Fees", "amount": "100.00"},
                    ],
                ),
            ],
        ),
        db_session, person.id,
    )
    txn2 = _txn(person, savings, description_raw="SELF TRANSFER TO MF", amount=Decimal("-400.00"))
    db_session.add(txn2)
    await db_session.commit()
    await apply_rules_to_txn(db_session, txn2.id, person.id)
    await db_session.refresh(txn2)
    assert txn2.txn_type == TxnType.investment
    splits = (await db_session.execute(
        TransactionSplit.__table__.select().where(TransactionSplit.transaction_id == txn2.id)
    )).all()
    assert len(splits) == 2


async def test_rule_groups_ordering_reorder_and_inactive_group(db_session):
    person, savings = await _setup(db_session)
    g_first = await post_rule_group(RuleGroupCreate(name="First", position=0), db_session, person.id)
    g_second = await post_rule_group(RuleGroupCreate(name="Second", position=1), db_session, person.id)

    r1 = await post_rule(
        CategoryRuleCreate(
            category="Groceries", label="r1",
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="store")]),
            group_id=g_first.id, position=0, priority=0,
        ),
        db_session, person.id,
    )
    r2 = await post_rule(
        CategoryRuleCreate(
            category="Shopping", label="r2",
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="store")]),
            group_id=g_second.id, position=0, priority=999,
        ),
        db_session, person.id,
    )
    txn = _txn(person, savings, description_raw="STORE PURCHASE")
    db_session.add(txn)
    await db_session.commit()

    await apply_rules(db_session, person.id)
    await db_session.refresh(txn)
    assert txn.category == "Groceries"  # group position beats higher priority

    # Move r2 into group 1 before r1 via reorder → r2 wins
    await reorder_rules(
        RuleReorderRequest(items=[
            RuleReorderItem(id=r2.id, group_id=g_first.id, position=0),
            RuleReorderItem(id=r1.id, group_id=g_first.id, position=1),
        ]),
        db_session, person.id,
    )
    await apply_rules(db_session, person.id)
    await db_session.refresh(txn)
    assert txn.category == "Shopping"

    # Deactivating the group skips its rules
    await patch_rule_group(g_first.id, RuleGroupUpdate(is_active=False), db_session, person.id)
    txn.category = None
    txn.user_category = None
    await db_session.commit()
    await apply_rules(db_session, person.id)
    await db_session.refresh(txn)
    assert txn.category is None

    await delete_rule_group(g_first.id, db_session, person.id)


async def test_rule_run_logs_and_health(db_session):
    person, savings = await _setup(db_session)
    rule = await post_rule(
        CategoryRuleCreate(
            category="Transport",
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="uber")]),
        ),
        db_session, person.id,
    )
    txn = _txn(person, savings, description_raw="UBER RIDE")
    db_session.add(txn)
    await db_session.commit()
    await apply_rules(db_session, person.id, trigger="nightly")

    runs = await get_rule_runs(db_session, person.id)
    assert runs
    assert runs[0].trigger == "nightly"
    assert runs[0].scanned == 1
    assert runs[0].changed == 1
    assert runs[0].rule_id is None

    health = await get_rules_health(db_session, person.id)
    assert isinstance(health.never_matched, list)
    # Make the rule look stale (created 10 days ago, never matched)
    rule_row = await db_session.get(CategoryRule, rule.id)
    rule_row.hit_count = 0
    rule_row.created_at = datetime.now(timezone.utc) - timedelta(days=10)
    await db_session.commit()
    health = await get_rules_health(db_session, person.id)
    assert any(item.id == rule.id for item in health.never_matched)


async def test_preview_simulates_draft_and_respects_existing_rules(db_session):
    person, savings = await _setup(db_session)
    # Existing rule wins over a lower-priority draft for the same text
    await post_rule(
        CategoryRuleCreate(
            category="Entertainment",
            priority=100,
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="swiggy")]),
        ),
        db_session, person.id,
    )
    txn = _txn(person, savings, description_raw="SWIGGY ORDER")
    db_session.add(txn)
    await db_session.commit()

    res = await preview_rule(
        RulePreviewRequest(
            category="Food & Dining",
            priority=10,
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="swiggy")]),
            actions=[RuleAction(type="set_category", category="Food & Dining")],
            limit=5,
        ),
        db_session, person.id,
    )
    # Existing higher-priority rule wins → draft matches 0
    assert res.match_count == 0

    res2 = await preview_rule(
        RulePreviewRequest(
            category="Food & Dining",
            priority=500,
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="swiggy")]),
            actions=[RuleAction(type="set_category", category="Food & Dining")],
            limit=5,
        ),
        db_session, person.id,
    )
    assert res2.match_count == 1
    sample = res2.samples[0]
    assert sample.result_category == "Food & Dining"
    assert sample.winning_rule_label == "Food & Dining"


async def test_export_import_rules_and_duplicates(db_session):
    person, _ = await _setup(db_session)
    await post_rule(
        CategoryRuleCreate(
            category="Groceries",
            conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="blinkit")]),
        ),
        db_session, person.id,
    )
    exported = await export_rules(db_session, person.id)
    assert len(exported) == 1
    assert exported[0].category == "Groceries"

    candidate = CategoryRuleCreate(
        category="Food & Dining",
        conditions=RuleConditionGroup(children=[RuleCondition(field="text", operator="contains", value="zomato")]),
    )
    dry = await import_rules(RuleImportRequest(rules=[candidate], dry_run=True), db_session, person.id)
    assert dry.dry_run and dry.would_create == 1 and dry.created == 0

    imported = await import_rules(RuleImportRequest(rules=[candidate]), db_session, person.id)
    assert imported.created == 1
    again = await import_rules(RuleImportRequest(rules=[candidate]), db_session, person.id)
    assert again.created == 0 and again.skipped_duplicates == 1


async def test_legacy_flat_rule_still_works_and_tag_condition(db_session):
    person, savings = await _setup(db_session)
    tag = Tag(id=uuid.uuid4(), person_id=person.id, name="reimbursable")
    db_session.add(tag)
    await db_session.commit()

    legacy = CategoryRule(
        id=uuid.uuid4(), person_id=person.id, source="user",
        pattern="snack", pattern_type="contains", category="Food & Dining",
        amount_min=Decimal("100"), amount_max=Decimal("500"),
        priority=10, is_active=True,
    )
    assert rule_covers(legacy, "UPI SNACK", Decimal("-400.00")) is True
    assert rule_covers(legacy, "UPI SNACK", Decimal("-40.00")) is False

    tag_rule = await post_rule(
        CategoryRuleCreate(
            category="Other",
            conditions=RuleConditionGroup(children=[RuleCondition(field="tag", operator="eq", value="reimbursable")]),
            actions=[RuleAction(type="set_notes", notes="tagged rule hit")],
        ),
        db_session, person.id,
    )
    txn = _txn(person, savings, description_raw="SOME TXN")
    db_session.add(txn)
    await db_session.commit()
    db_session.add(TransactionTag(transaction_id=txn.id, tag_id=tag.id))
    await db_session.commit()
    await apply_rules_to_txn(db_session, txn.id, person.id)
    await db_session.refresh(txn)
    assert txn.notes == "tagged rule hit"
    assert txn.category is None  # set_notes-only rule didn't touch category

    # Patch with explicit null clears label
    patched = await patch_rule(tag_rule.id, CategoryRuleUpdate(label=None), db_session, person.id)
    assert patched.label is None
