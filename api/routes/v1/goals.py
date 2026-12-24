"""Savings goals & account pledges (#2 from sure)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.models.planning import Goal, GoalPledge
from api.repos.holdings import get_latest_valuations

router = APIRouter()


class GoalPledgeRead(BaseModel):
    id: UUID
    holding_id: UUID
    holding_nickname: str
    pledge_pct: Decimal
    holding_value: Decimal
    pledged_value: Decimal


class GoalRead(BaseModel):
    id: UUID
    name: str
    target_amount: Decimal
    target_date: date | None
    color: str | None
    notes: str | None
    is_completed: bool
    current_amount: Decimal
    remaining: Decimal
    pct_complete: float
    pledges: list[GoalPledgeRead]
    created_at: datetime


class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Decimal = Field(gt=0)
    target_date: date | None = None
    color: str | None = Field(default=None, max_length=20)
    notes: str | None = None


class GoalUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    target_amount: Decimal | None = Field(default=None, gt=0)
    target_date: date | None = None
    color: str | None = Field(default=None, max_length=20)
    notes: str | None = None
    is_completed: bool | None = None


class GoalPledgeUpsert(BaseModel):
    holding_id: UUID
    pledge_pct: Decimal = Field(default=Decimal("100"), gt=0, le=100)


@router.get("", response_model=list[GoalRead])
async def list_goals(db: DB, person_id: PersonID):
    goals = (
        await db.execute(select(Goal).where(Goal.person_id == person_id).order_by(Goal.created_at.desc()))
    ).scalars().all()
    if not goals:
        return []

    goal_ids = [g.id for g in goals]
    pledges = (
        await db.execute(select(GoalPledge).where(GoalPledge.goal_id.in_(goal_ids)))
    ).scalars().all()

    holding_ids = list({p.holding_id for p in pledges})
    holdings_map: dict[UUID, Holding] = {}
    vals_map = {}
    if holding_ids:
        h_rows = (
            await db.execute(select(Holding).where(Holding.person_id == person_id, Holding.id.in_(holding_ids)))
        ).scalars().all()
        holdings_map = {h.id: h for h in h_rows}
        vals_map = await get_latest_valuations(db, list(holdings_map.keys()))

    pledges_by_goal: dict[UUID, list[GoalPledgeRead]] = {}
    for p in pledges:
        h = holdings_map.get(p.holding_id)
        if not h:
            continue
        snap = vals_map.get(p.holding_id)
        h_val = Decimal(str(snap.value)) if snap else Decimal("0")
        pct = Decimal(str(p.pledge_pct))
        pledged_val = (h_val * pct / Decimal("100")).quantize(Decimal("0.01"))
        pledges_by_goal.setdefault(p.goal_id, []).append(
            GoalPledgeRead(
                id=p.id,
                holding_id=p.holding_id,
                holding_nickname=h.nickname,
                pledge_pct=pct,
                holding_value=h_val,
                pledged_value=pledged_val,
            )
        )

    out: list[GoalRead] = []
    for g in goals:
        gp = pledges_by_goal.get(g.id, [])
        cur = sum((p.pledged_value for p in gp), Decimal("0"))
        target = Decimal(str(g.target_amount))
        rem = max(Decimal("0"), target - cur)
        pct = float((cur / target) * 100) if target > 0 else 0.0
        out.append(
            GoalRead(
                id=g.id,
                name=g.name,
                target_amount=target,
                target_date=g.target_date,
                color=g.color,
                notes=g.notes,
                is_completed=g.is_completed,
                current_amount=cur,
                remaining=rem,
                pct_complete=round(min(pct, 100.0), 1),
                pledges=gp,
                created_at=g.created_at,
            )
        )
    return out


@router.post("", response_model=GoalRead, status_code=201)
async def create_goal(body: GoalCreate, db: DB, person_id: PersonID):
    g = Goal(
        id=uuid4(),
        person_id=person_id,
        name=body.name.strip(),
        target_amount=body.target_amount,
        target_date=body.target_date,
        color=body.color,
        notes=body.notes,
    )
    db.add(g)
    await db.commit()
    await db.refresh(g)
    return GoalRead(
        id=g.id, name=g.name, target_amount=g.target_amount, target_date=g.target_date,
        color=g.color, notes=g.notes, is_completed=g.is_completed,
        current_amount=Decimal("0"), remaining=g.target_amount, pct_complete=0.0,
        pledges=[], created_at=g.created_at,
    )


@router.patch("/{goal_id}", response_model=GoalRead)
async def update_goal(goal_id: UUID, body: GoalUpdate, db: DB, person_id: PersonID):
    g = (
        await db.execute(select(Goal).where(Goal.id == goal_id, Goal.person_id == person_id))
    ).scalar_one_or_none()
    if not g:
        raise HTTPException(status_code=404, detail="Goal not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(g, k, v.strip() if isinstance(v, str) and k == "name" else v)
    await db.commit()
    all_goals = await list_goals(db=db, person_id=person_id)
    return next(x for x in all_goals if x.id == goal_id)


@router.delete("/{goal_id}", status_code=204)
async def delete_goal(goal_id: UUID, db: DB, person_id: PersonID):
    g = (
        await db.execute(select(Goal).where(Goal.id == goal_id, Goal.person_id == person_id))
    ).scalar_one_or_none()
    if not g:
        raise HTTPException(status_code=404, detail="Goal not found")
    await db.delete(g)
    await db.commit()


@router.post("/{goal_id}/pledges", response_model=GoalRead)
async def upsert_pledge(goal_id: UUID, body: GoalPledgeUpsert, db: DB, person_id: PersonID):
    g = (
        await db.execute(select(Goal).where(Goal.id == goal_id, Goal.person_id == person_id))
    ).scalar_one_or_none()
    if not g:
        raise HTTPException(status_code=404, detail="Goal not found")
    h = (
        await db.execute(select(Holding).where(Holding.id == body.holding_id, Holding.person_id == person_id))
    ).scalar_one_or_none()
    if not h:
        raise HTTPException(status_code=404, detail="Account/holding not found")
    existing = (
        await db.execute(
            select(GoalPledge).where(GoalPledge.goal_id == goal_id, GoalPledge.holding_id == body.holding_id)
        )
    ).scalar_one_or_none()
    if existing:
        existing.pledge_pct = body.pledge_pct
    else:
        db.add(GoalPledge(id=uuid4(), goal_id=goal_id, holding_id=body.holding_id, pledge_pct=body.pledge_pct))
    await db.commit()
    all_goals = await list_goals(db=db, person_id=person_id)
    return next(x for x in all_goals if x.id == goal_id)


@router.delete("/{goal_id}/pledges/{holding_id}", response_model=GoalRead)
async def remove_pledge(goal_id: UUID, holding_id: UUID, db: DB, person_id: PersonID):
    g = (
        await db.execute(select(Goal).where(Goal.id == goal_id, Goal.person_id == person_id))
    ).scalar_one_or_none()
    if not g:
        raise HTTPException(status_code=404, detail="Goal not found")
    p = (
        await db.execute(
            select(GoalPledge).where(GoalPledge.goal_id == goal_id, GoalPledge.holding_id == holding_id)
        )
    ).scalar_one_or_none()
    if p:
        await db.delete(p)
        await db.commit()
    all_goals = await list_goals(db=db, person_id=person_id)
    return next(x for x in all_goals if x.id == goal_id)
