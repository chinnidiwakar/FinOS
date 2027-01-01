"""
Categorization service.

Two layers:
  1. Rule-based  — applies category_rules (regex/contains/exact, priority-ordered)
  2. LLM batch   — Claude Haiku for transactions that don't match any rule

Critical invariant: NEVER write to user_category. Auto-categorization only
updates the `category` column. user_category is set manually by the user and
takes display precedence via COALESCE(user_category, category) in views.
"""

import logging
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import CategoryRule, Transaction, TxnType
from api.repos.category_rules import get_active_rules_ordered, record_rule_hits
from api.schemas.categories import STANDARD_CATEGORIES

logger = logging.getLogger(__name__)


# ── Rule engine ───────────────────────────────────────────────────────────────

def _matches(rule: CategoryRule, text: str) -> bool:
    pattern = (rule.pattern or "").strip()
    if not pattern:
        return True
    t = text.lower()
    p = pattern.lower()
    if rule.pattern_type == "contains":
        return p in t
    if rule.pattern_type == "exact":
        return t == p
    if rule.pattern_type == "regex":
        try:
            return bool(re.search(p, t, re.IGNORECASE))
        except re.error:
            logger.warning("Bad regex in rule %s: %r", rule.id, rule.pattern)
            return False
    return False


def _amount_covers(rule: CategoryRule, amount: Decimal | None) -> bool:
    if amount is None:
        return True
    value = abs(Decimal(amount))
    exact = getattr(rule, "amount_exact", None)
    minimum = getattr(rule, "amount_min", None)
    maximum = getattr(rule, "amount_max", None)
    if exact is not None and value != abs(Decimal(exact)):
        return False
    if minimum is not None and value < abs(Decimal(minimum)):
        return False
    if maximum is not None and value > abs(Decimal(maximum)):
        return False
    return True


def rule_covers(rule: CategoryRule, text: str, amount: Decimal | None = None) -> bool:
    """Whether `rule` would fire against `text` — the merchant_clean scoping
    check plus the pattern match, factored out so rule_learning.py can ask
    "is this merchant already covered?" using the exact same logic the rule
    engine itself uses, instead of a second, driftable copy of it."""
    if rule.merchant_clean and rule.merchant_clean.lower() not in text.lower():
        return False
    if not _amount_covers(rule, amount):
        return False
    return _matches(rule, text)


def _apply_rules_to_one(txn: Transaction, rules: list[CategoryRule]) -> tuple[int, UUID | None]:
    """
    Match `rules` (priority-ordered) against a single transaction, in place.
    Returns (changed_fields, matched_rule_id):
      - changed_fields: how many distinct fields changed (0-3: category,
        needs_review, txn_type) — matches apply_rules' original per-transaction
        counting so callers' logged "updated" counts are unaffected.
      - matched_rule_id: the rule that matched this pass (for hit-count
        telemetry), or None if nothing matched.
    """
    from api.schemas.transactions import CATEGORY_TO_TXN_TYPE, resolve_txn_type

    # "Not my money" rows are manually classified (nature + counterparty). Leave
    # their category/txn_type alone so automation can't silently reclassify them
    # back into spend/income. Clearing the nature is a user action.
    if txn.nature is not None:
        return 0, None

    # merchant_clean can be a truncated/lossy version of description_raw (e.g.
    # Axis SMS narrations get cut off by the carrier before we ever see them —
    # "SWIGGY INSTAMART PRIVATE LIM..." arrived as merchant_clean="SWIG"), which
    # used to hide the fuller text from every rule when merchant_clean was
    # merchant_clean-or-nothing. Search both so a rule can match whichever field
    # actually has the identifying text.
    target = " ".join(filter(None, [txn.merchant_clean, txn.description_raw]))
    is_refund = txn.txn_type == TxnType.refund
    changed_fields = 0
    matched_rule_id: UUID | None = None
    for rule in rules:
        # Ingest-detected refunds/EMI-reversals should only match structural
        # rules (Transfer / Credit Card Payment / Refund), never debit rules
        # like "EMI" or "Shopping".
        if is_refund and rule.category not in CATEGORY_TO_TXN_TYPE:
            continue
        if rule_covers(rule, target, txn.amount):
            matched_rule_id = rule.id
            if txn.category != rule.category:
                txn.category = rule.category
                txn.subcategory = rule.subcategory
                changed_fields += 1
            # Rules are deterministic — always clear the review flag
            if txn.needs_review:
                txn.needs_review = False
                changed_fields += 1
            break

    if is_refund and matched_rule_id is None and txn.category is None and txn.user_category is None:
        txn.category = "Refund"
        if txn.needs_review:
            txn.needs_review = False
        changed_fields += 1

    # Keep txn_type in sync with the effective category (user override wins).
    # Unconditional — not just inside the match branch above — so a category
    # set by an old LLM run or a manual edit, with no *current* rule matching
    # its text, still gets its txn_type corrected every pass instead of
    # staying stuck forever (found via a real ₹2.7L "Transfer"-categorized
    # balance that kept counting as spend because nothing ever revisited it).
    effective = txn.user_category or txn.category
    new_type = resolve_txn_type(effective, txn.txn_type)
    if txn.txn_type != new_type:
        txn.txn_type = new_type
        changed_fields += 1
    return changed_fields, matched_rule_id


async def apply_rules(
    session: AsyncSession,
    person_id: UUID,
    from_date: date | None = None,
    to_date: date | None = None,
) -> int:
    """
    Apply all active rules to every transaction owned by person_id.
    Updates `category` (and `subcategory`) but NEVER `user_category`.
    Returns the number of transactions whose category was set or changed.

    This is an O(transactions x rules) full sweep — appropriate for the
    nightly job and bulk statement imports, but too expensive to run after
    every single inserted SMS/email row (person history only grows). Use
    apply_rules_to_txn for that hot path instead.
    """
    rules = await get_active_rules_ordered(session, person_id)
    if not rules:
        return 0

    q = select(Transaction).where(Transaction.person_id == person_id)
    if from_date:
        q = q.where(Transaction.txn_date >= from_date)
    if to_date:
        q = q.where(Transaction.txn_date <= to_date)
    txns_result = await session.execute(q)
    txns = list(txns_result.scalars())

    updated = 0
    matched_rule_ids: list[UUID] = []
    for txn in txns:
        changed, matched_rule_id = _apply_rules_to_one(txn, rules)
        updated += changed
        if matched_rule_id is not None:
            matched_rule_ids.append(matched_rule_id)

    await record_rule_hits(session, matched_rule_ids)
    if updated or matched_rule_ids:
        await session.commit()
        logger.info("Rule engine: updated %d transactions for person %s", updated, person_id)
    return updated


async def apply_rules_to_txn(session: AsyncSession, txn_id: UUID, person_id: UUID) -> bool:
    """
    Apply all active rules to exactly one transaction — the per-ingest hot
    path (SMS/email insert a single row and immediately want it categorized).
    Same matching core as apply_rules, just scoped to one row instead of the
    person's entire history. Returns whether anything changed.
    """
    rules = await get_active_rules_ordered(session, person_id)
    if not rules:
        return False

    txn = await session.get(Transaction, txn_id)
    if txn is None or txn.person_id != person_id:
        return False

    changed_fields, matched_rule_id = _apply_rules_to_one(txn, rules)
    if matched_rule_id is not None:
        await record_rule_hits(session, [matched_rule_id])
    if changed_fields or matched_rule_id is not None:
        await session.commit()
    return bool(changed_fields)


# ── LLM batch categorization ──────────────────────────────────────────────────

class LLMSkipped(Exception):
    """Raised when LLM categorization is skipped with a user-visible reason."""


def _build_prompt(
    txn_lines: str, account_holder_name: str, exemplars: list[tuple[str, str]] | None = None
) -> str:
    categories_str = ", ".join(STANDARD_CATEGORIES)
    exemplar_block = ""
    if exemplars:
        exemplar_lines = "\n".join(f'- "{merchant}" → {category}' for merchant, category in exemplars)
        exemplar_block = f"""
{account_holder_name} has previously corrected these merchants to the category
shown — treat these as ground truth for this specific person (a name that
looks generic to you may be a specific family member, vendor, or landlord to
them). If a transaction below matches one of these merchants, use the same
category:
{exemplar_lines}
"""
    return f"""You are categorizing Indian bank transactions for {account_holder_name}.

Available categories: {categories_str}

Rules:
- Reply ONLY with lines in the format: UUID: Category
- Add a ? after the category if you are not confident, e.g. UUID: Other?
- Use exactly one of the available categories
- "Transfer" is ONLY for money moving to {account_holder_name}'s own other account
  (e.g. the narration names {account_holder_name} as the recipient, or shows a
  masked own-account number). A UPI/IMPS/NEFT payment to any OTHER named person
  is NOT a Transfer even though it uses the same P2A/peer-to-account rails — pick
  "Lending" if it looks like a loan or repayment, otherwise the best matching
  spend category (e.g. "Rent" for a recurring monthly payment to a landlord).
  Always add a ? after "Lending" specifically, even if you're confident — a
  personal name alone never proves a loan (it could be rent, a gift, a bill
  split), only {account_holder_name} actually knows the relationship.
- "Credit Card Payment" is ONLY a payment made TO the card issuer to settle
  the bill (e.g. via CRED, or a bank transfer to the card account). An
  SMS/email that ALERTS about a purchase MADE USING the card (e.g. "Rs.X is
  debited from your ... Credit Card ... and credited to VPA ...") is a normal
  purchase — categorize it by what was likely bought, not as a card payment.
- No explanations, no extra text
{exemplar_block}
Transactions:
{txn_lines}"""


async def _correction_exemplars(session: AsyncSession, person_id: UUID, limit: int = 30) -> list[tuple[str, str]]:
    """
    Up to `limit` (merchant text, category) pairs mined from this person's
    own `user_category` corrections — fed to the LLM as few-shot examples so
    it learns this household's specific calls (which personal names are
    Lending vs Rent vs Groceries) instead of guessing generically. Only
    merchants where every correction agrees are used (a single one-off
    correction is a weak signal for a prompt example — Step 2's rule
    learning already handles those as a suggestion instead), most-corrected
    merchant first.
    """
    from collections import Counter, defaultdict

    from api.services.recurring import series_key

    txns_result = await session.execute(
        select(Transaction.merchant_clean, Transaction.description_raw, Transaction.user_category)
        .where(Transaction.person_id == person_id, Transaction.user_category.isnot(None))
        .order_by(Transaction.txn_date.desc())
        .limit(2000)  # cap the scan; recent corrections are the most representative
    )
    groups: dict[str, list[str]] = defaultdict(list)
    labels: dict[str, str] = {}
    for merchant_clean, description_raw, user_category in txns_result.all():
        sk = series_key(description_raw, merchant_clean)
        if sk is None:
            continue
        _, key, label = sk
        groups[key].append(user_category)
        labels[key] = label

    consensus = [
        (labels[key], Counter(categories).most_common(1)[0][0], len(categories))
        for key, categories in groups.items()
        if len(set(categories)) == 1
    ]
    consensus.sort(key=lambda x: -x[2])  # most-corrected merchants first
    return [(label, category) for label, category, _ in consensus[:limit]]


# Categories that encode a *relationship/intent* between two people rather
# than what was bought — no bank narration can prove "this is a loan" vs. a
# gift, a bill split, or rent paid to a friend instead of a landlord. A fresh
# LLM guess here is never trustworthy on its own, so it's always forced to
# needs_review regardless of the model's own confidence — only a rule backed
# by >=2 of the user's own repeated corrections (rule_learning.py) may apply
# these confidently. Found 2026-07-11: several people got auto-tagged
# "Lending" from nothing but a personal name in the narration, and it was
# wrong for most of them.
_ALWAYS_REVIEW_CATEGORIES = {"Lending"}


def _parse_llm_response(text: str, txn_map: dict, categories: list) -> int:
    from api.schemas.transactions import CATEGORY_TO_TXN_TYPE, resolve_txn_type

    updated = 0
    for line in text.strip().splitlines():
        if ":" not in line:
            continue
        txn_id, _, raw_category = line.partition(":")
        txn_id = txn_id.strip()
        raw_category = raw_category.strip()
        unsure = raw_category.endswith("?")
        category = raw_category.rstrip("?").strip()
        if txn_id in txn_map and category in categories:
            txn = txn_map[txn_id]
            if txn.txn_type == TxnType.refund and category not in CATEGORY_TO_TXN_TYPE:
                category = "Refund"
                unsure = False
            txn.category = category
            txn.needs_review = unsure or category in _ALWAYS_REVIEW_CATEGORIES
            # Sync txn_type so LLM-categorized Investments/Transfers/CC payments
            # are excluded from spend just like rule-based ones (user override wins).
            effective = txn.user_category or txn.category
            txn.txn_type = resolve_txn_type(effective, txn.txn_type)
            updated += 1
    return updated


_GEMINI_MODEL_CACHE: str | None = None  # cached after first successful probe

# Models to try in order (cheapest/fastest first)
_GEMINI_CANDIDATES = [
    "gemini-flash-lite-latest",
    "gemini-2.0-flash-lite",
    "gemini-flash-latest",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
]


async def _probe_gemini_model(api_key: str) -> str:
    """Return the first model that accepts a tiny request. Result is cached."""
    global _GEMINI_MODEL_CACHE
    if _GEMINI_MODEL_CACHE:
        return _GEMINI_MODEL_CACHE

    import google.generativeai as genai
    genai.configure(api_key=api_key)

    for name in _GEMINI_CANDIDATES:
        try:
            m = genai.GenerativeModel(name)
            await m.generate_content_async("ok")
            _GEMINI_MODEL_CACHE = name
            logger.info("Gemini model selected: %s", name)
            return name
        except Exception:
            continue

    raise LLMSkipped(
        "No working Gemini model found. Check your API key and quota at "
        "https://ai.google.dev/gemini-api/docs/rate-limits"
    )


async def _call_gemini(prompt: str, max_tokens: int) -> str:
    global _GEMINI_MODEL_CACHE

    from api.core.config import settings
    import google.generativeai as genai

    from google.api_core.exceptions import ResourceExhausted, GoogleAPICallError

    model_name = await _probe_gemini_model(settings.gemini_api_key)
    genai.configure(api_key=settings.gemini_api_key)
    model = genai.GenerativeModel(
        model_name,
        generation_config=genai.GenerationConfig(max_output_tokens=max_tokens),
    )
    try:
        response = await model.generate_content_async(prompt)
        return response.text
    except ResourceExhausted:
        _GEMINI_MODEL_CACHE = None  # force re-probe next time
        raise LLMSkipped(
            "Gemini free-tier rate limit hit. Wait 60 seconds and try again."
        )
    except GoogleAPICallError as e:
        _GEMINI_MODEL_CACHE = None  # may have been a model-specific error
        raise LLMSkipped(f"Gemini API error: {e.message}")


async def _call_anthropic(prompt: str, max_tokens: int) -> str:
    from api.core.config import settings
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        response = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text
    except anthropic.BadRequestError as e:
        msg = str(e)
        if "credit" in msg.lower() or "balance" in msg.lower():
            raise LLMSkipped("Anthropic account has no credits. Add credits at console.anthropic.com → Plans & Billing.")
        raise LLMSkipped(f"Anthropic API error: {msg}")
    except anthropic.AuthenticationError:
        raise LLMSkipped("Invalid ANTHROPIC_API_KEY. Check your .env file.")


async def complete_text(prompt: str, max_tokens: int) -> str:
    """
    Provider-agnostic single LLM completion (Gemini Flash preferred, else Claude
    Haiku). Shared by categorization and recurring-series adjudication so the
    provider-selection logic lives in one place. Raises LLMSkipped if no key.
    """
    from api.core.config import settings

    use_gemini = bool(settings.gemini_api_key)
    use_anthropic = bool(settings.anthropic_api_key)
    if not use_gemini and not use_anthropic:
        raise LLMSkipped(
            "No LLM API key configured. Add GEMINI_API_KEY (free at aistudio.google.com) "
            "or ANTHROPIC_API_KEY to your .env file."
        )
    return await (_call_gemini(prompt, max_tokens) if use_gemini else _call_anthropic(prompt, max_tokens))


async def apply_llm_categorization(session: AsyncSession, person_id: UUID, batch_size: int = 80) -> int:
    """
    Categorize transactions using Gemini Flash (preferred) or Claude Haiku.
    Provider selected automatically: Gemini if GEMINI_API_KEY is set, else Anthropic.
    Only processes transactions where category IS NULL.
    Never touches user_category.
    Raises LLMSkipped with a user-visible message if no provider is available.
    """
    from api.core.config import settings

    use_gemini   = bool(settings.gemini_api_key)
    use_anthropic = bool(settings.anthropic_api_key)

    if not use_gemini and not use_anthropic:
        raise LLMSkipped(
            "No LLM API key configured. Add GEMINI_API_KEY (free at aistudio.google.com) "
            "or ANTHROPIC_API_KEY to your .env file."
        )

    txns_result = await session.execute(
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(Transaction.category.is_(None))
        .where(Transaction.nature.is_(None))  # never reclassify "not my money" rows
        .limit(batch_size)
    )
    txns = list(txns_result.scalars())

    if not txns:
        return 0

    from api.models.persons import Person
    person = await session.get(Person, person_id)
    account_holder_name = person.name if person else "the account holder"

    provider = "Gemini" if use_gemini else "Claude Haiku"
    logger.info("LLM categorization (%s): processing %d transactions", provider, len(txns))

    txn_lines = "\n".join(
        f"{t.id}: {' '.join(filter(None, [t.merchant_clean, t.description_raw]))}" for t in txns
    )
    exemplars = await _correction_exemplars(session, person_id)
    prompt = _build_prompt(txn_lines, account_holder_name, exemplars)
    max_tokens = len(txns) * 20

    text = await (_call_gemini(prompt, max_tokens) if use_gemini else _call_anthropic(prompt, max_tokens))

    txn_map = {str(t.id): t for t in txns}
    updated = _parse_llm_response(text, txn_map, STANDARD_CATEGORIES)

    if updated:
        await session.commit()
        logger.info("LLM categorization: %d transactions categorized via %s", updated, provider)

    return updated


# ── Combined job (used by scheduler + upload) ─────────────────────────────────

# Upper bound on LLM batches per run — protects against a pathological loop
# (e.g. the LLM keeps answering with categories we reject) while still letting
# a big statement import (hundreds of rows) fully categorize in one night.
_MAX_LLM_BATCHES = 10


async def run_categorization(session: AsyncSession, person_id: UUID, use_llm: bool = True) -> dict:
    rules_updated = await apply_rules(session, person_id)
    llm_updated = 0
    llm_skipped_reason = None
    if use_llm:
        try:
            # Loop until nothing is left uncategorized (or a batch makes no
            # progress) — a single 80-row batch used to leave large imports
            # partially categorized for days.
            for _ in range(_MAX_LLM_BATCHES):
                batch_updated = await apply_llm_categorization(session, person_id)
                llm_updated += batch_updated
                if batch_updated == 0:
                    break
        except LLMSkipped as e:
            llm_skipped_reason = str(e)
            logger.info("LLM skipped: %s", e)
    return {
        "rules_applied": rules_updated,
        "llm_applied": llm_updated,
        "total_updated": rules_updated + llm_updated,
        "llm_skipped_reason": llm_skipped_reason,
    }


async def run_categorization_job() -> None:
    """APScheduler entry point."""
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons

    async with AsyncSessionLocal() as session:
        persons = await list_persons(session)
        # Capture plain values before the loop: a rollback() below expires every
        # ORM object in the session, and a subsequent synchronous attribute
        # access (person.id/.name) on an expired object would need an implicit
        # lazy-load, which raises MissingGreenlet on an AsyncSession.
        person_ids_and_names = [(p.id, p.name) for p in persons]
        for person_id, person_name in person_ids_and_names:
            try:
                result = await run_categorization(session, person_id, use_llm=True)
                logger.info("Nightly categorization for %s: %s", person_name, result)
            except Exception:
                logger.exception("Nightly categorization failed for person %s", person_id)
                await session.rollback()  # a failed statement aborts the shared session's
                # transaction until rolled back — without this, every person after the
                # failing one would also fail on their first query.
