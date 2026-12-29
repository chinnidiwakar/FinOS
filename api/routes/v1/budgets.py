"""Monthly category budgets (#1 from sure)."""

from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select

from api.core.deps import DB, PersonID
from api.models.planning import Budget
from api.models.transactions import Transaction, TxnType
from api.schemas.spend import net_category_totals

router = APIRouter()

_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]


def _month_bounds(month: str | None) -> tuple[str, date, date]:
    if not month:
        today = date.today()
        return f"{today.year:04d}-{today.month:02d}", date(today.year, today.month, 1), date(
            today.year, today.month, calendar.monthrange(today.year, today.month)[1]
        )
    try:
        if len(month) != 7 or month[4] != "-":
            raise ValueError
        y, m = int(month[:4]), int(month[5:7])
        if not (1 <= m <= 12):
            raise ValueError
        return month, date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    except ValueError:
        raise HTTPException(status_code=422, detail=f"month must be YYYY-MM (got {month!r})")


class BudgetUpsert(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    monthly_limit: Decimal = Field(gt=0)
    alert_threshold_pct: int = Field(default=80, ge=1, le=100)


class BudgetRead(BaseModel):
    id: UUID
    category: str
    monthly_limit: Decimal
    alert_threshold_pct: int
    month: str
    spent: Decimal
    remaining: Decimal
    pct_used: float
    is_warning: bool
    is_over: bool
    updated_at: datetime


@router.get("", response_model=list[BudgetRead])
async def list_budgets(db: DB, person_id: PersonID, month: str | None = Query(default=None)):
    month_str, start, end = _month_bounds(month)
    budgets = (
        await db.execute(
            select(Budget)
            .where(Budget.person_id == person_id)
            .order_by(Budget.category.asc())
        )
    ).scalars().all()
    if not budgets:
        return []

    eff_cat = func.coalesce(Transaction.user_category, Transaction.category)
    spend_rows = (
        await db.execute(
            select(eff_cat.label("cat"), func.coalesce(func.sum(Transaction.amount), 0).label("total"))
            .where(
                and_(
                    Transaction.person_id == person_id,
                    Transaction.txn_date >= start,
                    Transaction.txn_date <= end,
                    Transaction.amount < 0,
                    Transaction.nature.is_(None),
                    Transaction.txn_type.notin_(_EXCLUDED),
                )
            )
            .group_by(eff_cat)
        )
    ).all()
    refund_rows = (
        await db.execute(
            select(eff_cat.label("cat"), func.coalesce(func.sum(Transaction.amount), 0).label("total"))
            .where(
                and_(
                    Transaction.person_id == person_id,
                    Transaction.txn_date >= start,
                    Transaction.txn_date <= end,
                    Transaction.amount > 0,
                    Transaction.nature.is_(None),
                    Transaction.txn_type == TxnType.refund,
                )
            )
            .group_by(eff_cat)
        )
    ).all()
    expense_by_cat = {r.cat: Decimal(str(r.total or 0)) for r in spend_rows if r.cat}
    refund_by_cat = {r.cat: Decimal(str(r.total or 0)) for r in refund_rows if r.cat}
    spent_by_cat = net_category_totals(expense_by_cat, refund_by_cat)

    out: list[BudgetRead] = []
    for b in budgets:
        spent = spent_by_cat.get(b.category, Decimal("0"))
        limit = Decimal(str(b.monthly_limit))
        remaining = limit - spent
        pct = float((spent / limit) * 100) if limit > 0 else 0.0
        is_over = spent > limit
        is_warning = (not is_over) and (pct >= b.alert_threshold_pct)
        out.append(
            BudgetRead(
                id=b.id,
                category=b.category,
                monthly_limit=limit,
                alert_threshold_pct=b.alert_threshold_pct,
                month=month_str,
                spent=spent,
                remaining=remaining,
                pct_used=round(pct, 1),
                is_warning=is_warning,
                is_over=is_over,
                updated_at=b.updated_at,
            )
        )
    return out


@router.put("", response_model=BudgetRead)
async def upsert_budget(body: BudgetUpsert, db: DB, person_id: PersonID, month: str | None = Query(default=None)):
    cat = body.category.strip()
    existing = (
        await db.execute(
            select(Budget).where(Budget.person_id == person_id, Budget.category == cat)
        )
    ).scalar_one_or_none()
    if existing:
        existing.monthly_limit = body.monthly_limit
        existing.alert_threshold_pct = body.alert_threshold_pct
        b = existing
    else:
        b = Budget(
            id=uuid4(),
            person_id=person_id,
            category=cat,
            monthly_limit=body.monthly_limit,
            alert_threshold_pct=body.alert_threshold_pct,
        )
        db.add(b)
    await db.commit()
    await db.refresh(b)
    items = await list_budgets(db=db, person_id=person_id, month=month)
    return next(x for x in items if x.id == b.id)


@router.delete("/{budget_id}", status_code=204)
async def delete_budget(budget_id: UUID, db: DB, person_id: PersonID):
    b = (
        await db.execute(select(Budget).where(Budget.id == budget_id, Budget.person_id == person_id))
    ).scalar_one_or_none()
    if not b:
        raise HTTPException(status_code=404, detail="Budget not found")
    await db.delete(b)
    await db.commit()
