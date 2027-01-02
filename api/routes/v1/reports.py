from datetime import date
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.planning import MonthlySnapshot, ReportPreset
from api.schemas.monte_carlo import MonteCarloRequest, MonteCarloResponse
from api.schemas.reports import (
    MonthlyComparison,
    MonthlySnapshotRead,
    MonthlyTrendPoint,
    ReportOverview,
    ReportPresetCreate,
    ReportPresetRead,
    SpendingVsNormal,
)
from api.services.monte_carlo import simulate_retirement_monte_carlo
from api.services.reports import (
    DEFAULT_WINDOW,
    MAX_WINDOW,
    MIN_WINDOW,
    monthly_comparison,
    monthly_overview,
    monthly_trend,
    parse_month,
    refresh_monthly_snapshot,
    shift_month_key,
    spending_vs_normal,
)

router = APIRouter()


@router.post("/monte-carlo", response_model=MonteCarloResponse)
async def post_monte_carlo(body: MonteCarloRequest, person_id: PersonID):
    return simulate_retirement_monte_carlo(body.plan, body.simulations, body.seed)


@router.get("/spending-vs-normal", response_model=SpendingVsNormal)
async def get_spending_vs_normal(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
    window: int = Query(default=DEFAULT_WINDOW, ge=MIN_WINDOW, le=MAX_WINDOW),
):
    try:
        parse_month(month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await spending_vs_normal(db, person_id, month, window)


@router.get("/overview", response_model=ReportOverview)
async def get_report_overview(
    db: DB,
    person_id: PersonID,
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
):
    try:
        return ReportOverview(**await monthly_overview(db, person_id, from_date, to_date))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/monthly-comparison", response_model=MonthlyComparison)
async def get_monthly_comparison(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
):
    try:
        return MonthlyComparison(**await monthly_comparison(db, person_id, month))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/monthly-trend", response_model=list[MonthlyTrendPoint])
async def get_monthly_trend(
    db: DB,
    person_id: PersonID,
    months: int = Query(default=12, ge=1, le=36),
    end_month: str | None = Query(default=None, description="YYYY-MM"),
):
    try:
        return [
            MonthlyTrendPoint(**point)
            for point in await monthly_trend(db, person_id, months, end_month)
        ]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ── Saved report presets ─────────────────────────────────────────────────────

@router.get("/presets", response_model=list[ReportPresetRead])
async def list_report_presets(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(ReportPreset)
            .where(ReportPreset.person_id == person_id)
            .order_by(ReportPreset.created_at.desc())
        )
    ).scalars().all()
    return list(rows)


@router.post("/presets", response_model=ReportPresetRead, status_code=201)
async def save_report_preset(body: ReportPresetCreate, db: DB, person_id: PersonID):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Preset name cannot be empty")
    existing = (
        await db.execute(
            select(ReportPreset).where(
                ReportPreset.person_id == person_id, ReportPreset.name == name
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.report_type = body.report_type
        existing.params = body.params
        await db.commit()
        await db.refresh(existing)
        return existing
    preset = ReportPreset(
        id=uuid4(),
        person_id=person_id,
        name=name,
        report_type=body.report_type,
        params=body.params,
    )
    db.add(preset)
    await db.commit()
    await db.refresh(preset)
    return preset


@router.delete("/presets/{preset_id}", status_code=204)
async def delete_report_preset(preset_id: UUID, db: DB, person_id: PersonID):
    preset = (
        await db.execute(
            select(ReportPreset).where(
                ReportPreset.id == preset_id, ReportPreset.person_id == person_id
            )
        )
    ).scalar_one_or_none()
    if preset is None:
        raise HTTPException(status_code=404, detail="Report preset not found")
    await db.delete(preset)
    await db.commit()


# ── Monthly snapshots ────────────────────────────────────────────────────────

@router.get("/snapshots", response_model=list[MonthlySnapshotRead])
async def get_monthly_snapshots(
    db: DB,
    person_id: PersonID,
    month: str | None = Query(default=None, description="YYYY-MM (refreshes this snapshot)"),
    refresh: bool = Query(default=False),
    limit: int = Query(default=12, ge=1, le=36),
):
    today = date.today()
    target_month = month or f"{today.year}-{today.month:02d}"
    try:
        parse_month(target_month)
        if month or refresh:
            await refresh_monthly_snapshot(
                db, person_id, target_month, refresh=True
            )
        else:
            await refresh_monthly_snapshot(
                db, person_id, target_month, refresh=False
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    earliest = shift_month_key(target_month, -(limit - 1))
    rows = (
        await db.execute(
            select(MonthlySnapshot)
            .where(
                MonthlySnapshot.person_id == person_id,
                MonthlySnapshot.month >= earliest,
                MonthlySnapshot.month <= target_month,
            )
            .order_by(MonthlySnapshot.month.desc())
            .limit(limit)
        )
    ).scalars().all()
    return list(rows)
