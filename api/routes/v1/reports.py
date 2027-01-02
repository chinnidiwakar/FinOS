from fastapi import APIRouter, HTTPException, Query

from api.core.deps import DB, PersonID
from api.schemas.monte_carlo import MonteCarloRequest, MonteCarloResponse
from api.schemas.reports import SpendingVsNormal
from api.services.monte_carlo import simulate_retirement_monte_carlo
from api.services.reports import DEFAULT_WINDOW, MAX_WINDOW, MIN_WINDOW, parse_month, spending_vs_normal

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
