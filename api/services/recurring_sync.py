"""
Recurring-series sync orchestrator.

Glues detection (api/services/recurring.detect_recurring) to persistence
(recurring_series) and the confidence-tiered review pipeline:

    detect → upsert into recurring_series (sticky-aware)
           → LLM-adjudicate the 'uncertain' candidates
           → promote / demote / queue for human review

Tier → status mapping (for detector-managed rows only; user verdicts are sticky):

    high / medium   → 'active'      (surfaced; expense series eligible for bill materialization)
    uncertain       → 'candidate'   (held back from analytics until adjudicated)

Detection covers outgoing payments (direction="expense") and recurring credits
such as salary/pension/rent received (direction="income"); income series are
persisted and surfaced but never materialized as subscription bills.

LLM adjudication of candidates:

    recurring (confident)  → 'active'      (confidence bumped to 'medium')
    one_off                → 'dismissed'   (auto-hidden; recoverable)
    unsure / no-LLM        → stays 'candidate'  → human review queue
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from api.models.recurring import ACTIVE, CANDIDATE, DISMISSED, RecurringSeries
from api.repos.recurring import list_series, upsert_series
from api.schemas.categories import STANDARD_CATEGORIES
from api.services.categorization import LLMSkipped, complete_text
from api.services.recurring import RecurringResult, detect_recurring

logger = logging.getLogger(__name__)

_CONFIDENT_TIERS = {"high", "medium"}


def _status_for(result: RecurringResult) -> str:
    return ACTIVE if result.confidence in _CONFIDENT_TIERS else CANDIDATE


async def _persist_detections(db: AsyncSession, person_id: UUID) -> list[RecurringResult]:
    results = await detect_recurring(db, person_id)
    for r in results:
        await upsert_series(
            db,
            person_id=person_id,
            merchant_key=r.merchant_key,
            merchant_label=r.merchant,
            direction=r.direction,
            kind=r.kind,
            cadence=r.cadence,
            confidence=r.confidence,
            status=_status_for(r),
            typical_amount=Decimal(str(r.typical_amount)),
            amount_varies=r.amount_varies,
            occurrences=r.occurrences,
            months_seen=r.months_seen,
            median_gap_days=r.median_gap_days,
            first_seen=r.first_seen,
            last_seen=r.last_seen,
            next_expected=r.next_expected,
            expected_amount=Decimal(str(r.expected_amount)) if r.expected_amount is not None else None,
            second_amount=Decimal(str(r.second_amount)) if r.second_amount is not None else None,
            variable_amount=r.variable_amount,
            source_account_id=r.source_account_id,
        )
    await db.flush()
    return results


# ── LLM adjudication ──────────────────────────────────────────────────────────

def _build_adjudication_prompt(candidates: list[RecurringSeries]) -> str:
    cats = ", ".join(STANDARD_CATEGORIES)
    lines = []
    for c in candidates:
        gap = f"{c.median_gap_days}d" if c.median_gap_days is not None else "?"
        lines.append(
            f"{c.id} | direction={c.direction} | merchant=\"{c.merchant_label}\" | seen {c.occurrences}x "
            f"over {c.months_seen} months | typical ₹{float(c.typical_amount):.0f}"
            f"{' (amount varies)' if c.amount_varies else ''} | median gap {gap}"
        )
    txn_block = "\n".join(lines)
    return f"""You are auditing candidate RECURRING transactions from Indian bank data.
A candidate is either an outgoing payment (subscription, utility/telecom bill,
rent, insurance premium, loan EMI, investment SIP) or an incoming credit
(salary, pension, rent received, interest, dividend) — something that repeats on
a schedule. One-off payments or transfers to individuals are NOT recurring even
if they appear a few times. Treat direction=income candidates as recurring income
when the cadence is stable (use categories like Salary, Rent Received,
Interest Income, Dividend Income).

For EACH candidate below, decide:
  - verdict: "recurring", "one_off", or "unsure"
  - cadence: "monthly", "quarterly", "annual", or "irregular"
  - category: one of [{cats}]

Reply ONLY with a JSON array, one object per candidate, no prose:
[{{"id": "<uuid>", "verdict": "recurring", "cadence": "monthly", "category": "Subscription"}}]

Candidates:
{txn_block}"""


def _parse_adjudication(text: str) -> dict[str, dict]:
    """Parse the LLM JSON array into {id: {...}}. Tolerant of code fences."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    m = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if not m:
        return {}
    try:
        rows = json.loads(m.group(0))
    except (json.JSONDecodeError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for row in rows:
        if isinstance(row, dict) and "id" in row:
            out[str(row["id"])] = row
    return out


async def adjudicate_candidates(db: AsyncSession, person_id: UUID, *, batch_size: int = 40) -> int:
    """
    Route un-adjudicated 'candidate' series through the LLM. Returns the number
    of candidates whose verdict was recorded. Silently no-ops (returns 0) when no
    LLM is configured — those candidates simply remain in the human review queue.
    """
    candidates = [
        s for s in await list_series(db, person_id, statuses=[CANDIDATE])
        if s.llm_verdict is None
    ][:batch_size]
    if not candidates:
        return 0

    prompt = _build_adjudication_prompt(candidates)
    try:
        text = await complete_text(prompt, max_tokens=len(candidates) * 40 + 200)
    except LLMSkipped as e:
        logger.info("recurring adjudication skipped: %s", e)
        return 0

    verdicts = _parse_adjudication(text)
    valid_cats = set(STANDARD_CATEGORIES)
    updated = 0
    for c in candidates:
        v = verdicts.get(str(c.id))
        if not v:
            continue
        verdict = str(v.get("verdict", "unsure")).lower()
        cadence = str(v.get("cadence", c.cadence)).lower()
        category = v.get("category")
        c.llm_verdict = verdict
        c.llm_reason = f"LLM: {verdict}"
        if category in valid_cats:
            c.suggested_category = category
        if cadence in {"monthly", "quarterly", "annual", "irregular"}:
            c.cadence = cadence
        if verdict == "recurring":
            c.status = ACTIVE
            c.confidence = "medium"   # LLM-backed, not detector-confident
        elif verdict == "one_off":
            c.status = DISMISSED
        # 'unsure' → stays a candidate for the human review queue
        updated += 1

    await db.commit()
    logger.info("recurring adjudication: %d/%d candidates judged for %s",
                updated, len(candidates), person_id)
    return updated


# ── Orchestrator ────────────────────────────────────────────────────────────────

async def sync_recurring_series(db: AsyncSession, person_id: UUID, *, use_llm: bool = True) -> dict:
    """
    Full pass: detect → persist → (optionally) LLM-adjudicate candidates.
    Returns counts for the API/job log.
    """
    results = await _persist_detections(db, person_id)
    await db.commit()

    tiers = {"high": 0, "medium": 0, "uncertain": 0}
    for r in results:
        tiers[r.confidence] = tiers.get(r.confidence, 0) + 1

    adjudicated = 0
    if use_llm and tiers.get("uncertain"):
        adjudicated = await adjudicate_candidates(db, person_id)

    return {
        "detected": len(results),
        "high": tiers["high"],
        "medium": tiers["medium"],
        "uncertain": tiers["uncertain"],
        "adjudicated": adjudicated,
    }


async def run_recurring_sync_job() -> None:
    """APScheduler entry point — sync recurring series for every person."""
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons

    async with AsyncSessionLocal() as db:
        persons = await list_persons(db)
        for person in persons:
            try:
                stats = await sync_recurring_series(db, person.id, use_llm=True)
                logger.info("recurring sync: %s — %s", person.name, stats)
            except Exception:
                logger.exception("recurring sync: failed for person %s", person.id)
