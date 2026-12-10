"""Reconcile insurance premium occurrences against imported bank/card transactions.

Invariant: A bank debit proves payment occurred; it NEVER automatically changes
``InsurancePolicy.policy_status`` (e.g., from lapsed to active).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent
from api.models.insurance import InsurancePolicy, PolicyPremium
from api.models.transactions import Transaction
from api.schemas.insurance import PolicyPremiumRead, PremiumReconcileResult, PremiumReconcileSuggestion
from api.services.insurance_premiums import update_premium
from api.schemas.insurance import PolicyPremiumUpdate

_STOPWORDS = {"india", "insurance", "life", "health", "general", "ltd", "limited", "co", "corp"}


def _provider_tokens(provider: str) -> list[str]:
    tokens = [t.lower() for t in re.split(r"[^a-zA-Z0-9]+", provider) if len(t) >= 3]
    return [t for t in tokens if t not in _STOPWORDS]


def score_premium_transaction_match(
    policy: InsurancePolicy,
    premium: PolicyPremium,
    *,
    txn_amount: Decimal,
    txn_date: date,
    txn_description: str,
) -> tuple[float, str] | None:
    """Score how likely a debit transaction matches an unpaid policy premium."""
    if txn_amount >= 0:
        return None
    debit_abs = abs(txn_amount)
    diff = abs(debit_abs - premium.expected_amount)
    if diff > Decimal("1.00"):
        return None

    grace = max(policy.grace_period_days or 30, 45)
    window_start = premium.due_date - timedelta(days=30)
    window_end = premium.due_date + timedelta(days=grace)
    if not (window_start <= txn_date <= window_end):
        return None

    desc_lower = (txn_description or "").lower()
    tokens = _provider_tokens(policy.provider)
    provider_hit = any(tok in desc_lower for tok in tokens)
    insurance_kw = any(k in desc_lower for k in ("insurance", "premium", "lic", "policy", "ergo", "bupa"))

    if diff == Decimal("0") and provider_hit:
        return (0.95, f"Exact amount and provider '{policy.provider}' match within due window")
    if diff <= Decimal("1.00") and (provider_hit or insurance_kw):
        return (0.80, "Amount and insurance keyword match within due window")
    if abs((txn_date - premium.due_date).days) <= 15 and diff == Decimal("0"):
        return (0.65, "Exact amount within 15 days of due date (needs confirmation)")
    return None


async def suggest_or_reconcile_premiums(
    db: AsyncSession,
    person_id: UUID,
    policy_id: UUID | None = None,
) -> PremiumReconcileResult:
    """Match unpaid premiums against unlinked debit transactions for this person."""
    prem_q = (
        select(PolicyPremium, InsurancePolicy)
        .join(InsurancePolicy, PolicyPremium.policy_id == InsurancePolicy.id)
        .where(
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.deleted_at.is_(None),
            PolicyPremium.payment_status.in_(("upcoming", "due", "overdue")),
            PolicyPremium.transaction_id.is_(None),
        )
        .order_by(PolicyPremium.due_date.asc())
    )
    if policy_id is not None:
        prem_q = prem_q.where(InsurancePolicy.id == policy_id)

    prem_rows = (await db.execute(prem_q)).all()
    if not prem_rows:
        return PremiumReconcileResult()

    linked_res = await db.execute(
        select(PolicyPremium.transaction_id)
        .join(InsurancePolicy, PolicyPremium.policy_id == InsurancePolicy.id)
        .where(
            InsurancePolicy.person_id == person_id,
            PolicyPremium.transaction_id.is_not(None),
        )
    )
    used_txn_ids = {r[0] for r in linked_res.all() if r[0] is not None}

    min_date = min(p.due_date for p, _ in prem_rows) - timedelta(days=35)
    txn_res = await db.execute(
        select(Transaction)
        .where(
            Transaction.person_id == person_id,
            Transaction.amount < 0,
            Transaction.txn_date >= min_date,
        )
        .order_by(Transaction.txn_date.desc())
    )
    txns = [t for t in txn_res.scalars().all() if t.id not in used_txn_ids]

    auto_reconciled: list[PolicyPremiumRead] = []
    suggestions: list[PremiumReconcileSuggestion] = []

    for premium, policy in prem_rows:
        candidates: list[tuple[Transaction, float, str]] = []
        for txn in txns:
            if txn.id in used_txn_ids:
                continue
            desc = f"{txn.merchant_clean or ''} {txn.description_raw or ''}".strip()
            scored = score_premium_transaction_match(
                policy,
                premium,
                txn_amount=Decimal(txn.amount),
                txn_date=txn.txn_date,
                txn_description=desc,
            )
            if scored is not None:
                candidates.append((txn, scored[0], scored[1]))

        if len(candidates) == 1 and candidates[0][1] >= 0.90:
            txn, _conf, reason = candidates[0]
            used_txn_ids.add(txn.id)
            premium.source = "reconciled"
            await update_premium(
                db,
                person_id,
                policy,
                premium,
                PolicyPremiumUpdate(
                    actual_amount=abs(Decimal(txn.amount)),
                    paid_date=txn.txn_date,
                    payment_status="paid",
                    transaction_id=txn.id,
                ),
            )
            db.add(
                AuditEvent(
                    event_type="insurance_premium_auto_reconciled",
                    entity_type="policy_premium",
                    entity_id=str(premium.id),
                    person_id=person_id,
                    actor="system",
                    payload={"transaction_id": str(txn.id), "reason": reason},
                )
            )
            auto_reconciled.append(PolicyPremiumRead.model_validate(premium))
        else:
            for txn, conf, reason in sorted(candidates, key=lambda c: c[1], reverse=True)[:3]:
                suggestions.append(
                    PremiumReconcileSuggestion(
                        premium_id=premium.id,
                        policy_id=policy.id,
                        policy_name=policy.policy_name,
                        provider=policy.provider,
                        due_date=premium.due_date,
                        expected_amount=Decimal(premium.expected_amount),
                        transaction_id=txn.id,
                        txn_date=txn.txn_date,
                        txn_amount=abs(Decimal(txn.amount)),
                        txn_description=(txn.merchant_clean or txn.description_raw or "").strip(),
                        confidence=conf,
                        reason=reason,
                    )
                )

    return PremiumReconcileResult(auto_reconciled=auto_reconciled, suggestions=suggestions)
