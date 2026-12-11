"""Premium schedule generation, bill integration, and payment tracking."""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent
from api.models.insurance import InsurancePolicy, PolicyPremium
from api.repos import bills as bills_repo
from api.schemas.insurance import PolicyPremiumCreate, PolicyPremiumUpdate

logger = logging.getLogger(__name__)

_FREQ_MONTHS: dict[str, int] = {
    "monthly": 1,
    "quarterly": 3,
    "half_yearly": 6,
    "yearly": 12,
}


def advance_due_date(d: date, frequency: str, *, anchor_day: int | None = None) -> date | None:
    """Return the next due date for a recurring frequency, clamping month-end / leap years."""
    months = _FREQ_MONTHS.get(frequency)
    if months is None:
        return None
    total_months = d.year * 12 + (d.month - 1) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    target_day = anchor_day if anchor_day is not None else d.day
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(target_day, last_day))


def _derive_initial_status(due_date: date, today: date) -> str:
    if due_date < today:
        return "overdue"
    if due_date == today:
        return "due"
    return "upcoming"


async def list_premiums(db: AsyncSession, policy_id: UUID) -> list[PolicyPremium]:
    res = await db.execute(
        select(PolicyPremium)
        .where(PolicyPremium.policy_id == policy_id)
        .order_by(PolicyPremium.due_date.desc())
    )
    return list(res.scalars().all())


async def get_premium_for_person(
    db: AsyncSession, person_id: UUID, premium_id: UUID
) -> tuple[PolicyPremium, InsurancePolicy] | None:
    res = await db.execute(
        select(PolicyPremium, InsurancePolicy)
        .join(InsurancePolicy, PolicyPremium.policy_id == InsurancePolicy.id)
        .where(
            PolicyPremium.id == premium_id,
            InsurancePolicy.person_id == person_id,
            InsurancePolicy.is_deleted.is_(False),
        )
    )
    row = res.first()
    return (row[0], row[1]) if row else None


async def _sync_bill_for_premium(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    premium: PolicyPremium,
) -> None:
    bill = await bills_repo.upsert_bill(
        db,
        person_id=person_id,
        kind="insurance",
        biller=f"{policy.provider} - {policy.policy_name}",
        due_date=premium.due_date,
        amount_due=premium.expected_amount,
        source="insurance",
        source_ref=f"policy:{policy.id}:{premium.due_date.isoformat()}",
        category="Insurance",
    )
    premium.bill_id = bill.id
    if premium.payment_status == "paid":
        paid_dt = (
            datetime.combine(premium.paid_date, datetime.min.time(), tzinfo=timezone.utc)
            if premium.paid_date
            else None
        )
        await bills_repo.mark_paid(
            db,
            person_id,
            bill.id,
            txn_id=premium.transaction_id,
            paid_at=paid_dt,
            source_ref=premium.insurer_reference or f"policy_premium:{premium.id}",
        )


async def generate_premium_occurrences(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    *,
    lookahead_days: int = 365,
    today: date | None = None,
) -> list[PolicyPremium]:
    """Idempotently create upcoming premium occurrences + Bills entries for an active policy."""
    if policy.policy_status != "active" or policy.is_deleted:
        return []
    if policy.premium_amount is None or policy.premium_amount <= 0 or policy.next_premium_date is None:
        return []

    ref_today = today or date.today()
    horizon = ref_today + timedelta(days=lookahead_days)
    anchor_day = policy.next_premium_date.day
    due: date | None = policy.next_premium_date
    created: list[PolicyPremium] = []

    # Cap iterations defensively so malformed dates never loop excessively.
    # Always include at least the policy's next_premium_date even if > horizon.
    for idx in range(24):
        if due is None or (idx > 0 and due > horizon):
            break
        existing_res = await db.execute(
            select(PolicyPremium).where(
                PolicyPremium.policy_id == policy.id,
                PolicyPremium.due_date == due,
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing is None:
            premium = PolicyPremium(
                policy_id=policy.id,
                due_date=due,
                expected_amount=Decimal(policy.premium_amount),
                payment_status=_derive_initial_status(due, ref_today),
                source="schedule",
            )
            db.add(premium)
            await db.flush()
            await _sync_bill_for_premium(db, person_id, policy, premium)
            created.append(premium)
        elif existing.bill_id is None:
            await _sync_bill_for_premium(db, person_id, policy, existing)

        if policy.premium_frequency == "single":
            break
        due = advance_due_date(due, policy.premium_frequency, anchor_day=anchor_day)

    return created


async def create_or_update_manual_premium(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    data: PolicyPremiumCreate,
) -> PolicyPremium:
    res = await db.execute(
        select(PolicyPremium).where(
            PolicyPremium.policy_id == policy.id,
            PolicyPremium.due_date == data.due_date,
        )
    )
    premium = res.scalar_one_or_none()
    if premium is None:
        premium = PolicyPremium(
            policy_id=policy.id,
            due_date=data.due_date,
            expected_amount=data.expected_amount,
            actual_amount=data.actual_amount,
            paid_date=data.paid_date,
            payment_status=data.payment_status,
            payment_method=data.payment_method,
            transaction_id=data.transaction_id,
            receipt_document_id=data.receipt_document_id,
            insurer_reference=data.insurer_reference,
            source=data.source,
        )
        db.add(premium)
    else:
        for field in (
            "expected_amount",
            "actual_amount",
            "paid_date",
            "payment_status",
            "payment_method",
            "transaction_id",
            "receipt_document_id",
            "insurer_reference",
            "source",
        ):
            val = getattr(data, field)
            if val is not None:
                setattr(premium, field, val)

    await db.flush()
    await _sync_bill_for_premium(db, person_id, policy, premium)
    await _maybe_advance_policy_next_due(db, policy, premium)
    db.add(
        AuditEvent(
            event_type="insurance_premium_recorded",
            entity_type="policy_premium",
            entity_id=premium.id,
            person_id=person_id,
            actor="user",
            payload={"policy_id": str(policy.id), "due_date": premium.due_date.isoformat()},
        )
    )
    return premium


async def update_premium(
    db: AsyncSession,
    person_id: UUID,
    policy: InsurancePolicy,
    premium: PolicyPremium,
    data: PolicyPremiumUpdate,
) -> PolicyPremium:
    for field, val in data.model_dump(exclude_unset=True).items():
        setattr(premium, field, val)
    if premium.payment_status == "paid":
        if premium.paid_date is None:
            premium.paid_date = date.today()
        if premium.actual_amount is None:
            premium.actual_amount = premium.expected_amount
    await db.flush()
    await _sync_bill_for_premium(db, person_id, policy, premium)
    await _maybe_advance_policy_next_due(db, policy, premium)
    db.add(
        AuditEvent(
            event_type="insurance_premium_updated",
            entity_type="policy_premium",
            entity_id=premium.id,
            person_id=person_id,
            actor="user",
            payload={"payment_status": premium.payment_status},
        )
    )
    return premium


async def _maybe_advance_policy_next_due(
    db: AsyncSession, policy: InsurancePolicy, premium: PolicyPremium
) -> None:
    """Advance next_premium_date when the current scheduled premium is paid; never alter policy_status."""
    if (
        premium.payment_status == "paid"
        and policy.next_premium_date == premium.due_date
        and policy.premium_frequency != "single"
    ):
        # Anchor on the intended day-of-month, NOT premium.due_date.day. A
        # monthly policy on the 31st has its February occurrence clamped to the
        # 28th; anchoring on 28 would silently move every later premium to the
        # 28th forever. The max day across the policy's generated occurrences
        # recovers the real anchor (31), falling back to the current day when
        # there's nothing better to go on.
        max_day_res = await db.execute(
            select(func.max(func.extract("day", PolicyPremium.due_date))).where(
                PolicyPremium.policy_id == policy.id
            )
        )
        anchor_day = int(max_day_res.scalar() or premium.due_date.day)
        nxt = advance_due_date(
            premium.due_date,
            policy.premium_frequency,
            anchor_day=anchor_day,
        )
        if nxt is not None:
            policy.next_premium_date = nxt


async def run_insurance_premiums_job() -> None:
    """APScheduler entry point — generate upcoming premium occurrences and reconcile."""
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons
    from api.services.insurance_reconciliation import suggest_or_reconcile_premiums

    async with AsyncSessionLocal() as db:
        persons = await list_persons(db)
        for person in persons:
            try:
                policies_res = await db.execute(
                    select(InsurancePolicy).where(
                        InsurancePolicy.person_id == person.id,
                        InsurancePolicy.is_deleted.is_(False),
                        InsurancePolicy.policy_status == "active",
                    )
                )
                generated = 0
                for policy in policies_res.scalars().all():
                    created = await generate_premium_occurrences(db, person.id, policy)
                    generated += len(created)
                rec = await suggest_or_reconcile_premiums(db, person.id)
                await db.commit()
                if generated or rec.auto_reconciled:
                    logger.info(
                        "insurance premiums job: %s — generated=%d auto_reconciled=%d",
                        person.name,
                        generated,
                        len(rec.auto_reconciled),
                    )
            except Exception:
                await db.rollback()
                logger.exception("insurance premiums job: failed for person %s", person.id)
