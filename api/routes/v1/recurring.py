"""
Recurring-series routes (/v1/recurring).

GET   /v1/recurring            — live series + the human review queue
POST  /v1/recurring/sync       — re-detect + LLM-adjudicate uncertain candidates
PATCH /v1/recurring/{id}       — record a user verdict (confirm/reject/dismiss/restore)
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException

from api.core.deps import DB, PersonID
from api.models.recurring import ACTIVE, CANDIDATE, CONFIRMED, DISMISSED, LIVE_STATUSES, REJECTED
from api.repos import recurring as repo
from api.schemas.recurring import (
    RecurringList,
    RecurringSeriesRead,
    RecurringSyncResult,
    RecurringVerdict,
)
from api.services.recurring_sync import sync_recurring_series

router = APIRouter()

_VALID_VERDICTS = {CONFIRMED, REJECTED, DISMISSED, ACTIVE}


@router.get("", response_model=RecurringList)
async def list_recurring(person_id: PersonID, db: DB):
    """Live series (active/confirmed) plus the candidate review queue."""
    live = await repo.list_series(db, person_id, statuses=list(LIVE_STATUSES))
    candidates = await repo.list_series(db, person_id, statuses=[CANDIDATE])
    return RecurringList(
        active=[RecurringSeriesRead.model_validate(s) for s in live],
        candidates=[RecurringSeriesRead.model_validate(s) for s in candidates],
    )


@router.post("/sync", response_model=RecurringSyncResult)
async def sync_recurring(person_id: PersonID, db: DB, use_llm: bool = True):
    """Re-run detection and (optionally) LLM adjudication of uncertain candidates."""
    stats = await sync_recurring_series(db, person_id, use_llm=use_llm)
    return RecurringSyncResult(**stats)


@router.patch("/{series_id}", response_model=RecurringSeriesRead)
async def patch_recurring(series_id: UUID, body: RecurringVerdict, person_id: PersonID, db: DB):
    if body.status not in _VALID_VERDICTS:
        raise HTTPException(
            status_code=400,
            detail=f"status must be one of {sorted(_VALID_VERDICTS)}",
        )
    series = await repo.set_status(db, person_id, series_id, body.status)
    if series is None:
        raise HTTPException(status_code=404, detail="Recurring series not found")
    await db.commit()
    return RecurringSeriesRead.model_validate(series)
