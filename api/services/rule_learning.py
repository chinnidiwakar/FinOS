"""
Rule-learning service.

Mines this person's transaction corrections (`user_category`) and turns
consistent, repeated corrections into personal `category_rules`, so a
merchant the user has corrected once (or twice) doesn't need re-correcting
forever. This is the "auto-learn" half of categorization — the rule engine
and LLM prompt (categorization.py) are the "apply" half.

Critical invariant: reads `user_category`, NEVER writes it (Never-break #2).
Only ever creates/updates rows this person owns (`person_id` set) — never
touches the global seed catalog.
"""

import logging
import re
from collections import Counter, defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import CategoryRule, NATURE_CATEGORY_LABELS, Transaction
from api.repos.category_rules import get_active_rules_ordered
from api.services.categorization import rule_covers
from api.services.recurring import series_key

logger = logging.getLogger(__name__)

# A learned rule's pattern must look like an actual merchant/recipient
# identifier, never a bare payment-rail token — this is the guardrail behind
# the twice-bitten "blanket Transfer rule hid ₹66k + ₹1L of real spend"
# incidents (both were rails-only patterns with no recipient check).
_RAIL_TOKEN_RE = re.compile(
    r"^(UPI|IMPS|NEFT|ACH|RD|NACH|P2[AM]|BANK ACCOUNT|PAYMENT FROM PHONE|ATM|CASH)\b",
    re.I,
)

_MIN_PATTERN_LEN = 5
_MIN_AGREEING_CORRECTIONS = 2
_LEARNED_RULE_PRIORITY = 112
# "Held for Others", "Lending", etc. are nature labels written into user_category
# for display; they must never become category rules.
_NATURE_CATEGORY_LABELS = frozenset(NATURE_CATEGORY_LABELS.values())


def _is_safe_pattern(pattern: str, category: str) -> bool:
    """Reject rail-shaped or too-generic patterns before they ever become a rule."""
    if len(pattern) < _MIN_PATTERN_LEN:
        return False
    if _RAIL_TOKEN_RE.match(pattern):
        return False
    if category == "Transfer" and len(pattern.split()) < 2:
        # A Transfer rule must be anchored to a recipient name (>=2 tokens,
        # e.g. "Meena Sharma"), never a single generic word.
        return False
    return True


async def learn_rules_from_corrections(session: AsyncSession, person_id: UUID) -> dict:
    """
    Mine `user_category` corrections into personal `category_rules`.

    - >=2 corrections for one merchant, all agreeing on a category, with no
      active rule already covering it for that category -> an ACTIVE
      learned rule (fires immediately).
    - Exactly 1 correction, or >=2 that disagree -> the same rule but
      `is_active=False` — a *suggestion* surfaced in the Categories UI for
      one-click approval, never auto-applied from a single data point.

    Idempotent: re-running updates existing learned rules in place (keyed on
    (person_id, pattern)) rather than duplicating them, so a rule can be
    promoted from suggestion to active as more corrections arrive, or its
    category updated if the consensus shifts.
    """
    txns_result = await session.execute(
        select(Transaction.merchant_clean, Transaction.description_raw, Transaction.user_category)
        .where(Transaction.person_id == person_id, Transaction.user_category.isnot(None))
    )

    groups: dict[str, list[str]] = defaultdict(list)  # key -> [user_category, ...]
    labels: dict[str, str] = {}
    for merchant_clean, description_raw, user_category in txns_result.all():
        if user_category in _NATURE_CATEGORY_LABELS:
            continue
        sk = series_key(description_raw, merchant_clean)
        if sk is None:
            continue
        _, key, label = sk
        groups[key].append(user_category)
        labels[key] = label

    existing_active_rules = await get_active_rules_ordered(session, person_id)
    person_rules_result = await session.execute(
        select(CategoryRule).where(CategoryRule.person_id == person_id)
    )
    person_rules_by_pattern = {r.pattern.lower(): r for r in person_rules_result.scalars()}

    created = updated = skipped_unsafe = skipped_covered = 0

    for key, categories in groups.items():
        label = labels[key]
        counts = Counter(categories)
        consensus_category, consensus_count = counts.most_common(1)[0]
        agreeing = consensus_count == len(categories) and len(categories) >= _MIN_AGREEING_CORRECTIONS

        pattern = label
        if not _is_safe_pattern(pattern, consensus_category):
            skipped_unsafe += 1
            continue

        # Skip if an active rule already covers this text with the SAME
        # category — truly redundant, nothing to learn. A match with a
        # DIFFERENT category is NOT skipped: that's exactly the case where
        # the user keeps correcting away a wrong auto-guess (e.g. a global
        # seed rule), and a personal rule at equal priority outranks a
        # global one (see get_active_rules_ordered's person-first tiebreak).
        already_covered = any(
            r.category == consensus_category and rule_covers(r, pattern)
            for r in existing_active_rules
        )
        if already_covered:
            skipped_covered += 1
            continue

        existing = person_rules_by_pattern.get(pattern.lower())
        if existing is not None and existing.source == "learned":
            changed = False
            if existing.category != consensus_category:
                existing.category = consensus_category
                changed = True
            if existing.is_active != agreeing:
                existing.is_active = agreeing
                changed = True
            if changed:
                updated += 1
        elif existing is None:
            session.add(CategoryRule(
                person_id=person_id,
                source="learned",
                pattern=pattern,
                pattern_type="contains",
                category=consensus_category,
                priority=_LEARNED_RULE_PRIORITY,
                is_active=agreeing,
                conditions={
                    "op": "and",
                    "children": [{"field": "text", "operator": "contains", "value": pattern}],
                },
                actions=[{"type": "set_category", "category": consensus_category}],
            ))
            created += 1
        # else: existing is a 'user' rule with this same pattern text —
        # leave it untouched; a person's own hand-written rule always wins.

    await session.commit()
    result = {
        "created": created,
        "updated": updated,
        "skipped_unsafe": skipped_unsafe,
        "skipped_covered": skipped_covered,
        "merchants_seen": len(groups),
    }
    logger.info("Rule learning for person %s: %s", person_id, result)
    return result


async def run_rule_learning_job() -> None:
    """APScheduler entry point — mirrors run_categorization_job's per-person
    try/except + rollback pattern (a failed statement aborts the shared
    session's transaction until rolled back)."""
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons

    async with AsyncSessionLocal() as session:
        persons = await list_persons(session)
        person_ids_and_names = [(p.id, p.name) for p in persons]
        for person_id, person_name in person_ids_and_names:
            try:
                result = await learn_rules_from_corrections(session, person_id)
                logger.info("Rule learning for %s: %s", person_name, result)
            except Exception:
                logger.exception("Rule learning failed for person %s", person_id)
                await session.rollback()
