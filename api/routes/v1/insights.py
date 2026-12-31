"""Typed tracking insights feed."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.core.deps import DB, PersonID
from api.services.insights import acknowledge_insight, refresh_insights_for_person

router = APIRouter()


class InsightRead(BaseModel):
    id: UUID
    insight_type: str
    priority: str
    status: str
    title: str
    body: str
    dedup_key: str
    payload: dict = {}
    created_at: datetime
    acknowledged_at: datetime | None = None

    model_config = {"from_attributes": True}


@router.get("", response_model=list[InsightRead])
async def list_insights(db: DB, person_id: PersonID):
    rows = await refresh_insights_for_person(db, person_id)
    return [InsightRead.model_validate(r) for r in rows]


@router.post("/{insight_id}/ack", response_model=InsightRead)
async def ack_insight(insight_id: UUID, db: DB, person_id: PersonID):
    row = await acknowledge_insight(db, person_id, insight_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Insight not found")
    return InsightRead.model_validate(row)
