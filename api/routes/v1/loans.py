"""Loans / EMI Tracker routes (#13): CRUD + amortization schedule."""

from __future__ import annotations

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.sure_advanced import Loan

router = APIRouter()

VALID_LOAN_TYPES = {"home", "car", "personal", "education", "gold", "credit_line", "other"}


def calculate_emi(principal: Decimal, annual_rate_pct: Decimal, tenure_months: int) -> Decimal:
    """Standard reducing-balance EMI formula rounded to 2 decimal places."""
    if tenure_months <= 0 or principal <= 0:
        return Decimal("0.00")
    r = float(annual_rate_pct) / 12.0 / 100.0
    p = float(principal)
    if r <= 0:
        return (principal / Decimal(tenure_months)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    factor = (1.0 + r) ** tenure_months
    emi = p * r * factor / (factor - 1.0)
    return Decimal(str(emi)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _add_months(d: date, months: int) -> date:
    total = (d.year * 12 + (d.month - 1)) + months
    year = total // 12
    month = (total % 12) + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def build_amortization_schedule(
    balance: Decimal,
    annual_rate_pct: Decimal,
    emi: Decimal,
    start_date: date,
    emi_day: int,
    max_months: int = 480,
) -> list[dict]:
    """Compute remaining month-by-month amortization schedule from current balance."""
    schedule: list[dict] = []
    if balance <= 0 or emi <= 0:
        return schedule
    monthly_rate = float(annual_rate_pct) / 12.0 / 100.0
    bal = float(balance)
    emi_f = float(emi)
    today = date.today()
    first_due = date(today.year, today.month, min(max(emi_day, 1), calendar.monthrange(today.year, today.month)[1]))
    if first_due < today:
        first_due = _add_months(first_due, 1)
    if start_date > first_due:
        first_due = start_date

    for m in range(1, max_months + 1):
        interest = round(bal * monthly_rate, 2)
        if emi_f <= interest and monthly_rate > 0:
            # Negative amortization guard — stop cleanly.
            break
        principal_paid = min(bal, round(emi_f - interest, 2))
        payment = round(principal_paid + interest, 2)
        bal = max(0.0, round(bal - principal_paid, 2))
        due = _add_months(first_due, m - 1)
        schedule.append({
            "month": m,
            "date": due.isoformat(),
            "emi": f"{payment:.2f}",
            "principal": f"{principal_paid:.2f}",
            "interest": f"{interest:.2f}",
            "balance": f"{bal:.2f}",
        })
        if bal <= 0.01:
            break
    return schedule


# ── Schemas ──────────────────────────────────────────────────────────────────

class LoanCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    lender: str | None = Field(default=None, max_length=120)
    loan_type: str = Field(default="personal")
    principal_amount: Decimal = Field(..., gt=0)
    outstanding_balance: Decimal | None = Field(default=None, ge=0)
    annual_interest_rate: Decimal = Field(..., ge=0, le=100)
    tenure_months: int = Field(..., ge=1, le=600)
    start_date: date
    emi_amount: Decimal | None = Field(default=None, gt=0)
    emi_day: int = Field(default=5, ge=1, le=28)
    holding_id: UUID | None = None
    notes: str | None = None


class LoanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    lender: str | None = Field(default=None, max_length=120)
    loan_type: str | None = None
    outstanding_balance: Decimal | None = Field(default=None, ge=0)
    annual_interest_rate: Decimal | None = Field(default=None, ge=0, le=100)
    emi_amount: Decimal | None = Field(default=None, gt=0)
    emi_day: int | None = Field(default=None, ge=1, le=28)
    notes: str | None = None
    is_active: bool | None = None


class LoanRead(BaseModel):
    id: UUID
    name: str
    lender: str | None
    loan_type: str
    principal_amount: Decimal
    outstanding_balance: Decimal
    annual_interest_rate: Decimal
    tenure_months: int
    start_date: date
    emi_amount: Decimal
    emi_day: int
    holding_id: UUID | None
    notes: str | None
    is_active: bool
    paid_pct: float
    months_remaining: int
    total_interest_remaining: Decimal
    payoff_date: date | None


class LoansSummaryResponse(BaseModel):
    loans: list[LoanRead]
    total_outstanding: Decimal
    total_monthly_emi: Decimal
    total_interest_remaining: Decimal


def _to_loan_read(loan: Loan) -> LoanRead:
    sched = build_amortization_schedule(
        loan.outstanding_balance,
        loan.annual_interest_rate,
        loan.emi_amount,
        loan.start_date,
        loan.emi_day,
    )
    interest_rem = sum((Decimal(row["interest"]) for row in sched), Decimal("0.00"))
    payoff = date.fromisoformat(sched[-1]["date"]) if sched else None
    paid_pct = (
        round(float(max(Decimal("0"), loan.principal_amount - loan.outstanding_balance) / loan.principal_amount * 100), 1)
        if loan.principal_amount > 0
        else 0.0
    )
    return LoanRead(
        id=loan.id,
        name=loan.name,
        lender=loan.lender,
        loan_type=loan.loan_type,
        principal_amount=loan.principal_amount,
        outstanding_balance=loan.outstanding_balance,
        annual_interest_rate=loan.annual_interest_rate,
        tenure_months=loan.tenure_months,
        start_date=loan.start_date,
        emi_amount=loan.emi_amount,
        emi_day=loan.emi_day,
        holding_id=loan.holding_id,
        notes=loan.notes,
        is_active=loan.is_active,
        paid_pct=paid_pct,
        months_remaining=len(sched),
        total_interest_remaining=interest_rem.quantize(Decimal("0.01")),
        payoff_date=payoff,
    )


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("", response_model=LoansSummaryResponse)
async def list_loans(db: DB, person_id: PersonID):
    rows = (
        await db.execute(select(Loan).where(Loan.person_id == person_id).order_by(Loan.is_active.desc(), Loan.created_at.desc()))
    ).scalars().all()
    items = [_to_loan_read(r) for r in rows]
    active = [i for i in items if i.is_active]
    return LoansSummaryResponse(
        loans=items,
        total_outstanding=sum((i.outstanding_balance for i in active), Decimal("0.00")).quantize(Decimal("0.01")),
        total_monthly_emi=sum((i.emi_amount for i in active), Decimal("0.00")).quantize(Decimal("0.01")),
        total_interest_remaining=sum((i.total_interest_remaining for i in active), Decimal("0.00")).quantize(Decimal("0.01")),
    )


@router.post("", response_model=LoanRead, status_code=201)
async def create_loan(body: LoanCreate, db: DB, person_id: PersonID):
    loan_type = body.loan_type if body.loan_type in VALID_LOAN_TYPES else "other"
    emi = body.emi_amount or calculate_emi(body.principal_amount, body.annual_interest_rate, body.tenure_months)
    balance = body.outstanding_balance if body.outstanding_balance is not None else body.principal_amount
    loan = Loan(
        person_id=person_id,
        name=body.name.strip(),
        lender=body.lender.strip() if body.lender else None,
        loan_type=loan_type,
        principal_amount=body.principal_amount,
        outstanding_balance=balance,
        annual_interest_rate=body.annual_interest_rate,
        tenure_months=body.tenure_months,
        start_date=body.start_date,
        emi_amount=emi,
        emi_day=body.emi_day,
        holding_id=body.holding_id,
        notes=body.notes,
        is_active=True,
    )
    db.add(loan)
    await db.commit()
    await db.refresh(loan)
    return _to_loan_read(loan)


@router.patch("/{loan_id}", response_model=LoanRead)
async def update_loan(loan_id: UUID, body: LoanUpdate, db: DB, person_id: PersonID):
    loan = (
        await db.execute(select(Loan).where(Loan.id == loan_id, Loan.person_id == person_id))
    ).scalar_one_or_none()
    if not loan:
        raise HTTPException(status_code=404, detail="Loan not found")
    data = body.model_dump(exclude_unset=True)
    if "loan_type" in data and data["loan_type"] not in VALID_LOAN_TYPES:
        data["loan_type"] = "other"
    for key, value in data.items():
        setattr(loan, key, value)
    await db.commit()
    await db.refresh(loan)
    return _to_loan_read(loan)


@router.delete("/{loan_id}")
async def delete_loan(loan_id: UUID, db: DB, person_id: PersonID):
    loan = (
        await db.execute(select(Loan).where(Loan.id == loan_id, Loan.person_id == person_id))
    ).scalar_one_or_none()
    if not loan:
        raise HTTPException(status_code=404, detail="Loan not found")
    await db.delete(loan)
    await db.commit()
    return {"ok": True}


@router.get("/{loan_id}/schedule")
async def get_loan_schedule(loan_id: UUID, db: DB, person_id: PersonID):
    loan = (
        await db.execute(select(Loan).where(Loan.id == loan_id, Loan.person_id == person_id))
    ).scalar_one_or_none()
    if not loan:
        raise HTTPException(status_code=404, detail="Loan not found")
    schedule = build_amortization_schedule(
        loan.outstanding_balance,
        loan.annual_interest_rate,
        loan.emi_amount,
        loan.start_date,
        loan.emi_day,
    )
    return {
        "loan_id": str(loan.id),
        "name": loan.name,
        "emi_amount": f"{loan.emi_amount:.2f}",
        "schedule": schedule,
    }
