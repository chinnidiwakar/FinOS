from fastapi import APIRouter, HTTPException, Query

from api.core.deps import DB, PersonID
from api.schemas.transfer_matches import (
    ConfirmTransferMatchRequest,
    ConfirmTransferMatchResponse,
    RejectTransferMatchRequest,
    TransferMatchRead,
)
from api.services.transfer_matching import (
    TransferMatchError,
    confirm_transfer_match,
    find_transfer_matches,
    reject_transfer_pair,
)

router = APIRouter()


@router.get("", response_model=list[TransferMatchRead])
async def list_transfer_matches(
    db: DB,
    person_id: PersonID,
    limit: int = Query(default=50, ge=1, le=200),
):
    limit = limit if isinstance(limit, int) else 50
    return await find_transfer_matches(db, person_id, limit)


@router.post("/confirm", response_model=ConfirmTransferMatchResponse)
async def confirm_transfer_match_route(
    body: ConfirmTransferMatchRequest, db: DB, person_id: PersonID
):
    try:
        pair_id = await confirm_transfer_match(
            db, person_id, body.debit_id, body.credit_id, body.kind, body.fee_amount
        )
    except TransferMatchError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    return ConfirmTransferMatchResponse(ok=True, transfer_pair_id=pair_id)


@router.post("/reject")
async def reject_transfer_match_route(
    body: RejectTransferMatchRequest, db: DB, person_id: PersonID
):
    try:
        await reject_transfer_pair(db, person_id, body.txn_a_id, body.txn_b_id)
    except TransferMatchError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    return {"ok": True}
