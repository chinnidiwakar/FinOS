from fastapi import APIRouter, HTTPException, Query

from api.core.deps import DB, PersonID
from api.schemas.portfolio_analytics import (
    AllocationRead,
    PerformanceRead,
    TargetsUpdate,
    XrayRead,
)
from api.services import portfolio_analytics as analytics

router = APIRouter()


@router.get("/performance", response_model=PerformanceRead)
async def portfolio_performance(
    db: DB, person_id: PersonID, period: str = Query(default="1Y")
):
    try:
        return await analytics.performance(db, person_id, period)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/xray", response_model=XrayRead)
async def portfolio_xray(db: DB, person_id: PersonID):
    return await analytics.xray(db, person_id)


@router.get("/allocation", response_model=AllocationRead)
async def portfolio_allocation(db: DB, person_id: PersonID):
    return await analytics.allocation(db, person_id)


@router.put("/targets", response_model=AllocationRead)
async def portfolio_targets(body: TargetsUpdate, db: DB, person_id: PersonID):
    try:
        await analytics.save_targets(db, person_id, body.targets)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await analytics.allocation(db, person_id)
