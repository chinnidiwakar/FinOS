"""
Rules engine v2 — structured conditions + ordered actions.

Condition tree (JSONB on `category_rules.conditions`):
    {"op": "and"|"or", "children": [ <leaf> | <group> ... ]}
    leaf: {"field": <field>, "operator": <op>, "value": <value>}

Legacy flat columns (`pattern`, `pattern_type`, `merchant_clean`, `amount_*`)
are synthesised into an equivalent condition tree when `conditions` is empty,
so seed/old rules keep working unchanged.

Actions (JSONB list on `category_rules.actions`):
    set_category, set_merchant, set_notes, append_notes,
    set_tags / add_tags / remove_tags, mark_transfer, split, ai_categorize.
A rule without `actions` gets the implicit legacy `set_category`.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import (
    TransactionSplit,
    TxnType,
)
from api.schemas.categories import RULE_FIELDS, RULE_OPERATORS

logger = logging.getLogger(__name__)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


# ── Conditions ────────────────────────────────────────────────────────────────

_LEGACY_OP_MAP = {"contains": "contains", "exact": "exact", "regex": "regex"}


def legacy_conditions(rule: Any) -> dict:
    children: list[dict] = []
    merchant_clean = _get(rule, "merchant_clean")
    if merchant_clean:
        children.append(
            {"field": "merchant_clean", "operator": "contains", "value": merchant_clean}
        )
    exact = _get(rule, "amount_exact")
    minimum = _get(rule, "amount_min")
    maximum = _get(rule, "amount_max")
    if exact is not None:
        children.append({"field": "amount", "operator": "eq", "value": str(exact)})
    if minimum is not None:
        children.append({"field": "amount", "operator": "gte", "value": str(minimum)})
    if maximum is not None:
        children.append({"field": "amount", "operator": "lte", "value": str(maximum)})
    pattern = (_get(rule, "pattern") or "").strip()
    if pattern:
        pattern_type = _get(rule, "pattern_type") or "contains"
        children.append(
            {
                "field": "text",
                "operator": _LEGACY_OP_MAP.get(pattern_type, "contains"),
                "value": pattern,
            }
        )
    return {"op": "and", "children": children}


def rule_conditions(rule: Any) -> dict:
    raw = _get(rule, "conditions")
    if raw:
        return raw if isinstance(raw, dict) else {}
    return legacy_conditions(rule)


def _txn_context(txn: Any, tags: set[str] | None = None) -> dict:
    txn_type = _get(txn, "txn_type")
    nature = _get(txn, "nature")
    txn_date = _get(txn, "txn_date")
    amount = _get(txn, "amount")
    try:
        amount_dec = abs(Decimal(str(amount))) if amount is not None else Decimal("0")
    except (InvalidOperation, ValueError):
        amount_dec = Decimal("0")
    return {
        "text": " ".join(filter(None, [_get(txn, "merchant_clean"), _get(txn, "description_raw")])),
        "description": _get(txn, "description_raw") or "",
        "merchant_clean": _get(txn, "merchant_clean") or "",
        "notes": _get(txn, "notes") or "",
        "category": _get(txn, "category"),
        "user_category": _get(txn, "user_category"),
        "txn_type": getattr(txn_type, "value", txn_type),
        "account_id": str(_get(txn, "account_id") or ""),
        "source": _get(txn, "source"),
        "nature": getattr(nature, "value", nature),
        "confidence": _get(txn, "confidence"),
        "direction": "credit" if (amount_dec and _as_decimal(amount) > 0) else "debit",
        "amount": amount_dec,
        "txn_date": txn_date.isoformat() if hasattr(txn_date, "isoformat") else str(txn_date or ""),
        "is_pending": bool(_get(txn, "is_pending")),
        "tags": tags or set(),
    }


def _as_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.0001"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes"}


def _leaf_matches(leaf: dict, ctx: dict) -> bool:
    field = str(leaf.get("field", "")).lower()
    operator = str(leaf.get("operator", "contains")).lower()
    value = leaf.get("value")

    if field not in RULE_FIELDS and field != "text":
        logger.warning("Rule condition has unknown field %r", field)
        return False
    if operator not in RULE_OPERATORS:
        logger.warning("Rule condition has unknown operator %r", operator)
        return False

    actual = ctx.get(field)

    if operator == "is_null":
        return actual is None
    if operator == "is_empty":
        if actual is None:
            return True
        if isinstance(actual, (str, list, tuple, set, dict)):
            return len(actual) == 0
        return False

    # Tag conditions: value can be a name/id or list; tags set holds both
    # lowercase names and string ids.
    if field == "tag":
        tags: set[str] = ctx.get("tags") or set()
        values = value if isinstance(value, (list, tuple, set)) else [value]
        wanted = {str(v).strip().lower() for v in values if v is not None and str(v).strip()}
        if not wanted:
            return True
        hit = any((w in tags) or (w.lower() in tags) for w in wanted)
        if operator in {"eq", "exact", "in", "contains"}:
            return hit
        if operator in {"neq", "not_contains"}:
            return not hit
        return False

    if field == "amount":
        try:
            left = _as_decimal(actual)
        except Exception:
            return False
        if operator == "between":
            if isinstance(value, (list, tuple)) and len(value) == 2:
                lo, hi = _as_decimal(value[0]), _as_decimal(value[1])
            elif isinstance(value, str) and "," in value:
                parts = value.split(",", 1)
                lo, hi = _as_decimal(parts[0]), _as_decimal(parts[1])
            else:
                return False
            return lo <= left <= hi
        try:
            right = _as_decimal(value)
        except Exception:
            return False
        if operator in {"eq", "exact"}:
            return left == right
        if operator == "neq":
            return left != right
        if operator == "gt":
            return left > right
        if operator == "gte":
            return left >= right
        if operator == "lt":
            return left < right
        if operator == "lte":
            return left <= right
        return False

    if field == "is_pending" or isinstance(actual, bool):
        want = _as_bool(value)
        if operator in {"eq", "exact"}:
            return bool(actual) == want
        if operator == "neq":
            return bool(actual) != want
        return False

    left = actual
    if operator == "in":
        if isinstance(value, (list, tuple, set, str)):
            raw_values = value.split(",") if isinstance(value, str) else value
        else:
            raw_values = [value]
        candidates = {str(v).strip().lower() for v in raw_values}
        return str(left or "").strip().lower() in candidates

    left_text = "" if left is None else str(left)
    right_text = "" if value is None else str(value)

    if operator == "contains":
        return right_text.lower() in left_text.lower()
    if operator == "not_contains":
        return right_text.lower() not in left_text.lower()
    if operator in {"exact", "eq"}:
        return left_text.strip().lower() == right_text.strip().lower()
    if operator == "neq":
        return left_text.strip().lower() != right_text.strip().lower()
    if operator == "starts_with":
        return left_text.lower().startswith(right_text.lower())
    if operator == "ends_with":
        return left_text.lower().endswith(right_text.lower())
    if operator == "regex":
        if not right_text:
            return True
        try:
            return bool(re.search(right_text, left_text, re.IGNORECASE))
        except re.error:
            logger.warning("Bad regex in rule condition: %r", right_text)
            return False
    if operator == "between":
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return str(value[0]).lower() <= left_text.lower() <= str(value[1]).lower()
        return False
    return False


def evaluate_conditions(conditions: dict | None, ctx: dict) -> bool:
    if not conditions:
        return True
    children = conditions.get("children")
    if children is not None:
        vals = [evaluate_conditions(child, ctx) for child in children]
        if not vals:
            return True
        return any(vals) if str(conditions.get("op", "and")).lower() == "or" else all(vals)
    if "field" in conditions:
        return _leaf_matches(conditions, ctx)
    # Unknown node shape — treat as no-op match so a malformed tree never
    # silently rewrites transactions.
    logger.warning("Ignoring malformed rule condition node: %r", conditions)
    return False


def rule_matches(rule: Any, txn: Any, tags: set[str] | None = None) -> bool:
    return evaluate_conditions(rule_conditions(rule), _txn_context(txn, tags))


def rule_covers_text(rule: Any, text: str, amount: Decimal | None = None) -> bool:
    ctx = {
        "text": text,
        "description": text,
        "merchant_clean": text,
        "notes": "",
        "category": None,
        "user_category": None,
        "txn_type": None,
        "account_id": "",
        "source": None,
        "nature": None,
        "confidence": None,
        "direction": "debit",
        "amount": abs(Decimal(amount)) if amount is not None else Decimal("0"),
        "txn_date": "",
        "is_pending": False,
        "tags": set(),
    }
    return evaluate_conditions(rule_conditions(rule), ctx)


# ── Actions ───────────────────────────────────────────────────────────────────

_KIND_TO_TYPE = {
    "transfer": TxnType.transfer,
    "cc_payment": TxnType.cc_payment,
    "loan_payment": TxnType.loan_payment,
    "investment": TxnType.investment,
}
_KIND_TO_CATEGORY = {
    "transfer": "Transfer",
    "cc_payment": "Credit Card Payment",
    "loan_payment": "Loan Payment",
    "investment": "Investments",
}


def rule_actions(rule: Any) -> list[dict]:
    raw = _get(rule, "actions")
    if raw:
        return [a for a in raw if isinstance(a, dict)]
    category = _get(rule, "category")
    if not category:
        return []
    return [
        {
            "type": "set_category",
            "category": category,
            "subcategory": _get(rule, "subcategory"),
        }
    ]


def rule_effective_category(rule: Any) -> str | None:
    for action in rule_actions(rule):
        if str(action.get("type", "")).lower() == "set_category":
            return action.get("category") or _get(rule, "category")
    return _get(rule, "category") or None


def canonical_signature(conditions: Any, actions: Any) -> str:
    """Stable JSON signature for duplicate detection (JSONB reorders keys)."""
    return json.dumps(
        {"conditions": conditions, "actions": actions},
        sort_keys=True,
        default=str,
    )


def rule_signature(rule: Any) -> str:
    return canonical_signature(rule_conditions(rule), rule_actions(rule))


def apply_actions_sync(txn: Any, actions: list[dict], pending: list | None = None) -> int:
    """Apply sync actions in place; returns number of changed fields.

    Tag / split actions require DB access and are appended to `pending`
    (as (txn, action)) for `flush_pending_actions` to execute asynchronously.
    """
    changed = 0
    for action in actions:
        atype = str(action.get("type", "")).lower()
        if atype == "set_category":
            cat = action.get("category")
            sub = action.get("subcategory")
            if cat and txn.category != cat:
                txn.category = cat
                if sub is not None:
                    txn.subcategory = sub
                changed += 1
            elif cat and sub is not None and txn.subcategory != sub:
                txn.subcategory = sub
                changed += 1
        elif atype == "set_merchant":
            val = str(action.get("merchant") or "").strip()
            if val and txn.merchant_clean != val:
                txn.merchant_clean = val
                changed += 1
        elif atype == "set_notes":
            val = action.get("notes")
            if txn.notes != val:
                txn.notes = val
                changed += 1
        elif atype == "append_notes":
            val = str(action.get("notes") or "").strip()
            if val and val not in (txn.notes or ""):
                txn.notes = f"{txn.notes}; {val}" if txn.notes else val
                changed += 1
        elif atype == "mark_transfer":
            kind = str(action.get("kind") or "transfer").lower()
            new_type = _KIND_TO_TYPE.get(kind, TxnType.transfer)
            if txn.txn_type != new_type:
                txn.txn_type = new_type
                changed += 1
            cat = _KIND_TO_CATEGORY.get(kind, "Transfer")
            if not txn.user_category and txn.category != cat:
                txn.category = cat
                changed += 1
        elif atype == "ai_categorize":
            if txn.user_category is None:
                if txn.category is not None:
                    txn.category = None
                    changed += 1
                if not txn.needs_review:
                    txn.needs_review = True
                    changed += 1
        elif atype in {"set_tags", "add_tags", "remove_tags", "split"}:
            if pending is not None:
                pending.append((txn, action))
                changed += 1
        else:
            logger.warning("Ignoring unknown rule action %r", action.get("type"))
    return changed


async def _resolve_tags(
    session: AsyncSession, person_id: UUID, action: dict
) -> list[UUID]:
    from api.models.planning import Tag

    tag_ids: list[UUID] = []
    raw_ids = action.get("tag_ids") or []
    for raw in raw_ids:
        try:
            tag_ids.append(UUID(str(raw)))
        except (ValueError, AttributeError):
            continue
    names = action.get("tags") or []
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    if names:
        existing = (
            await session.execute(select(Tag).where(Tag.person_id == person_id))
        ).scalars().all()
        by_name = {t.name.lower(): t for t in existing}
        for name in names:
            cleaned = str(name).strip().lstrip("#")
            if not cleaned:
                continue
            tag = by_name.get(cleaned.lower())
            if tag is None:
                tag = Tag(id=uuid.uuid4(), person_id=person_id, name=cleaned)
                session.add(tag)
                await session.flush()
                by_name[cleaned.lower()] = tag
            tag_ids.append(tag.id)
    return list(dict.fromkeys(tag_ids))


async def flush_pending_actions(
    session: AsyncSession, person_id: UUID, pending: list[tuple[Any, dict]]
) -> None:
    """Execute DB-touching actions (tags, splits) collected during a sweep."""
    from api.models.planning import TransactionTag

    for txn, action in pending:
        atype = str(action.get("type", "")).lower()
        if atype == "split":
            allocations = action.get("allocations") or []
            total = abs(Decimal(str(txn.amount or 0)))
            rows: list[tuple[Decimal, str, str | None, str | None]] = []
            for alloc in allocations:
                if not isinstance(alloc, dict):
                    continue
                category = str(alloc.get("category") or "").strip()
                if not category:
                    continue
                sub = alloc.get("subcategory")
                if alloc.get("pct") is not None and alloc.get("amount") is None:
                    try:
                        amt = (total * Decimal(str(alloc["pct"])) / Decimal("100")).quantize(
                            Decimal("0.01")
                        )
                    except (InvalidOperation, ValueError):
                        continue
                else:
                    try:
                        amt = Decimal(str(alloc.get("amount"))).quantize(Decimal("0.01"))
                    except (InvalidOperation, ValueError):
                        continue
                if amt <= 0:
                    continue
                rows.append((amt, category, sub, alloc.get("notes")))
            if len(rows) < 2:
                continue
            if abs(sum(r[0] for r in rows) - total) > Decimal("0.01"):
                logger.warning(
                    "Skipping split action for txn %s: allocations sum %.2f != %.2f",
                    txn.id, sum(r[0] for r in rows), total,
                )
                continue
            await session.execute(
                sa_delete(TransactionSplit).where(TransactionSplit.transaction_id == txn.id)
            )
            for amt, category, sub, notes in rows:
                session.add(
                    TransactionSplit(
                        id=uuid.uuid4(),
                        transaction_id=txn.id,
                        amount=amt,
                        category=category,
                        subcategory=sub,
                        notes=notes,
                    )
                )
            continue

        tag_ids = await _resolve_tags(session, person_id, action)
        if not tag_ids:
            continue
        if atype == "set_tags":
            await session.execute(
                sa_delete(TransactionTag).where(TransactionTag.transaction_id == txn.id)
            )
            for tid in tag_ids:
                session.add(TransactionTag(transaction_id=txn.id, tag_id=tid))
        elif atype == "add_tags":
            existing = set(
                (
                    await session.execute(
                        select(TransactionTag.tag_id).where(
                            TransactionTag.transaction_id == txn.id
                        )
                    )
                ).scalars().all()
            )
            for tid in tag_ids:
                if tid not in existing:
                    session.add(TransactionTag(transaction_id=txn.id, tag_id=tid))
        elif atype == "remove_tags":
            await session.execute(
                sa_delete(TransactionTag).where(
                    TransactionTag.transaction_id == txn.id,
                    TransactionTag.tag_id.in_(tag_ids),
                )
            )


async def load_txn_tags_map(
    session: AsyncSession, person_id: UUID, txn_ids: list[UUID] | None = None
) -> dict[UUID, set[str]]:
    """Map transaction id → set of tag names + ids (lowercase) for rule tag conditions."""
    from api.models.planning import Tag, TransactionTag

    q = (
        select(TransactionTag.transaction_id, Tag)
        .join(Tag, Tag.id == TransactionTag.tag_id)
        .where(Tag.person_id == person_id)
    )
    if txn_ids is not None:
        if not txn_ids:
            return {}
        q = q.where(TransactionTag.transaction_id.in_(txn_ids))
    rows = (await session.execute(q)).all()
    out: dict[UUID, set[str]] = {}
    for txn_id, tag in rows:
        bucket = out.setdefault(txn_id, set())
        bucket.add(tag.name.lower())
        bucket.add(str(tag.id).lower())
    return out


async def record_rule_run(
    session: AsyncSession,
    *,
    person_id: UUID,
    trigger: str,
    scanned: int,
    matched_by_rule: dict[UUID, int],
    changed_by_rule: dict[UUID, int],
    changed_txns: int,
    started_at: datetime,
    duration_ms: int,
) -> None:
    from api.models.transactions import RuleRunLog

    finished = datetime.now(timezone.utc)
    total_matched = sum(matched_by_rule.values())
    session.add(
        RuleRunLog(
            id=uuid.uuid4(),
            person_id=person_id,
            rule_id=None,
            trigger=trigger,
            scanned=scanned,
            matched=total_matched,
            changed=changed_txns,
            started_at=started_at,
            finished_at=finished,
            duration_ms=duration_ms,
        )
    )
    for rule_id, matched in matched_by_rule.items():
        session.add(
            RuleRunLog(
                id=uuid.uuid4(),
                person_id=person_id,
                rule_id=rule_id,
                trigger=trigger,
                scanned=scanned,
                matched=matched,
                changed=changed_by_rule.get(rule_id, 0),
                started_at=started_at,
                finished_at=finished,
                duration_ms=duration_ms,
            )
        )
    await session.flush()
