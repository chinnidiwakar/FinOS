"""
Credential-based connector endpoints for Groww and MFCentral.

These are not OAuth flows — the user pastes credentials (TOTP token/secret
for Groww, PAN + security answer for MFCentral) which are stored
Fernet-encrypted in connector_settings.

GET  /connectors/groww          → status (configured, last_synced_at, holdings_count)
PUT  /connectors/groww          → save credentials
POST /connectors/groww/sync     → trigger immediate sync
DELETE /connectors/groww        → remove credentials

GET  /connectors/mfcentral        → status (configured, pan_masked, last_synced_at, holdings_count)
PUT  /connectors/mfcentral        → save credentials (PAN + security question answer)
PUT  /connectors/mfcentral/token  → save a Bearer token harvested from a mobile WebView login
POST /connectors/mfcentral/sync   → try the stored token first (no browser), else full automation
DELETE /connectors/mfcentral      → remove credentials
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from api.core.deps import DB, PersonID
from api.repos import connector_settings as repo

logger = logging.getLogger(__name__)
router = APIRouter()

_GROWW_KEYS = ["totp_token", "totp_secret"]
_MFCENTRAL_KEYS = ["pan", "security_answer"]


# ── Shared helpers ──────────────────────────────────────────────────────────

async def _holdings_count(db: DB, person_id, holding_types: list[str]) -> int:
    r = await db.execute(
        text("SELECT COUNT(*) FROM holdings WHERE person_id=:pid AND holding_type = ANY(:types)"),
        {"pid": str(person_id), "types": holding_types},
    )
    return r.scalar() or 0


async def _last_synced(db: DB, person_id, source: str) -> str | None:
    r = await db.execute(
        text("""
            SELECT MAX(hv.as_of_date) FROM holding_valuations hv
            JOIN holdings h ON h.id = hv.holding_id
            WHERE h.person_id = :pid AND hv.source = :src
        """),
        {"pid": str(person_id), "src": source},
    )
    val = r.scalar()
    return str(val) if val else None


# ── Groww ────────────────────────────────────────────────────────────────────

class GrowwStatus(BaseModel):
    configured: bool
    last_synced_at: str | None = None
    holdings_count: int = 0


class GrowwCredentials(BaseModel):
    totp_token: str
    totp_secret: str


class GrowwSyncResult(BaseModel):
    created: int
    updated: int
    skipped: int
    as_of: str
    total_invested: float
    total_current: float
    total_pnl: float


@router.get("/groww", response_model=GrowwStatus)
async def groww_status(person_id: PersonID, db: DB):
    configured = await repo.is_configured(db, person_id, "groww", _GROWW_KEYS)
    if not configured:
        return GrowwStatus(configured=False)
    return GrowwStatus(
        configured=True,
        last_synced_at=await _last_synced(db, person_id, "groww"),
        holdings_count=await _holdings_count(db, person_id, ["stock", "etf"]),
    )


@router.put("/groww", response_model=GrowwStatus)
async def groww_save(body: GrowwCredentials, person_id: PersonID, db: DB):
    await repo.set_many(db, person_id, "groww", {
        "totp_token":  body.totp_token.strip(),
        "totp_secret": body.totp_secret.strip(),
    })
    return GrowwStatus(
        configured=True,
        last_synced_at=await _last_synced(db, person_id, "groww"),
        holdings_count=await _holdings_count(db, person_id, ["stock", "etf"]),
    )


@router.post("/groww/sync", response_model=GrowwSyncResult)
async def groww_sync(person_id: PersonID, db: DB):
    token  = await repo.get(db, person_id, "groww", "totp_token")
    secret = await repo.get(db, person_id, "groww", "totp_secret")
    if not token or not secret:
        raise HTTPException(status_code=400, detail="Groww credentials not configured")

    from sync.groww_api_sync import sync_groww_api
    try:
        result = await sync_groww_api(db, person_id, token, secret)
    except Exception as e:
        logger.exception("groww_sync: failed for person %s", person_id)
        raise HTTPException(status_code=502, detail=str(e)) from e

    return GrowwSyncResult(**result)


@router.delete("/groww")
async def groww_disconnect(person_id: PersonID, db: DB):
    await repo.delete_connector(db, person_id, "groww")
    return {"ok": True}


# ── MFCentral ────────────────────────────────────────────────────────────────

class MFCentralStatus(BaseModel):
    configured: bool
    pan_masked: str | None = None
    last_synced_at: str | None = None
    holdings_count: int = 0
    # Whether a Bearer token is currently on file — the only sync path since
    # the OTP+Playwright automation fallback was dropped (2026-08-06). This
    # field is deleted the moment sync_mfcentral gets it rejected, so its
    # mere presence is an honest signal ("still connected"), not just "was
    # connected once". False here means sync will fail until reconnected via
    # the WebView.
    token_connected: bool = False


class MFCentralCredentials(BaseModel):
    pan: str
    security_answer: str


class MFCentralSyncResult(BaseModel):
    created: int
    updated: int
    skipped: int
    as_of: str
    total_invested: float
    total_current: float
    total_pnl: float


def _mask_pan(pan: str) -> str:
    return (pan[:2] + "•" * (len(pan) - 4) + pan[-2:]).upper() if len(pan) >= 4 else "••••"


@router.get("/mfcentral", response_model=MFCentralStatus)
async def mfcentral_status(person_id: PersonID, db: DB):
    configured = await repo.is_configured(db, person_id, "mfcentral", _MFCENTRAL_KEYS)
    token_connected = bool(await repo.get(db, person_id, "mfcentral", "bearer_token"))
    if not configured:
        return MFCentralStatus(configured=False, token_connected=token_connected)
    pan = await repo.get(db, person_id, "mfcentral", "pan")
    return MFCentralStatus(
        configured=True,
        pan_masked=_mask_pan(pan) if pan else None,
        last_synced_at=await _last_synced(db, person_id, "cams_cas"),
        holdings_count=await _holdings_count(db, person_id, ["mutual_fund"]),
        token_connected=token_connected,
    )


@router.put("/mfcentral", response_model=MFCentralStatus)
async def mfcentral_save(body: MFCentralCredentials, person_id: PersonID, db: DB):
    await repo.set_many(db, person_id, "mfcentral", {
        "pan":             body.pan.strip().upper(),
        "security_answer": body.security_answer,
    })
    pan = body.pan.strip().upper()
    token_connected = bool(await repo.get(db, person_id, "mfcentral", "bearer_token"))
    return MFCentralStatus(
        configured=True,
        pan_masked=_mask_pan(pan),
        last_synced_at=await _last_synced(db, person_id, "cams_cas"),
        holdings_count=await _holdings_count(db, person_id, ["mutual_fund"]),
        token_connected=token_connected,
    )


@router.post("/mfcentral/sync", response_model=MFCentralSyncResult)
async def mfcentral_sync(person_id: PersonID, db: DB):
    from sync.mfcentral_sync import sync_mfcentral

    result = await sync_mfcentral(db, person_id)
    if not result["ok"]:
        logger.error("mfcentral_sync: failed for person %s — %s", person_id, result["msg"])
        raise HTTPException(status_code=502, detail=result["msg"])

    return MFCentralSyncResult(**{k: v for k, v in result.items() if k != "ok"})


class MFCentralTokenRequest(BaseModel):
    token: str
    req_id: str
    mobile: str


@router.put("/mfcentral/token")
async def mfcentral_save_token(body: MFCentralTokenRequest, person_id: PersonID, db: DB):
    """
    Stores a Bearer token harvested from a mobile WebView login (see
    finos-kmp's MFCentralConnectScreen) — the only credential
    sync_mfcentral() uses since the OTP + Playwright automation fallback
    was dropped (2026-08-06). Same auth as every other connector route
    (session cookie via PersonID) — the mobile app is already logged into
    FinOS itself when it calls this, this is not the sms_ingest_token
    per-device credential.

    Verifies the token actually works (a real getportfolio call) before
    reporting success — 2026-08-07: a harvested-but-dead token (stale
    WebView session, anti-bot rejection, etc) used to get stored and
    reported as "connected" with zero verification, so the user had no way
    to know a reconnect had actually failed until the next scheduled sync
    silently errored. On verification failure the token is cleared rather
    than left on file, mirroring sync_mfcentral()'s own cleanup-on-reject.
    """
    await repo.set_many(db, person_id, "mfcentral", {
        "bearer_token": body.token,
        "req_id":       body.req_id,
        "mobile":       body.mobile,
    })

    pan = await repo.get(db, person_id, "mfcentral", "pan")
    if not pan:
        # Token is real and stored, but sync_mfcentral() also requires PAN
        # (set via a separate credential step) — be honest that this alone
        # isn't enough for a sync to succeed yet, rather than claim success.
        return {"ok": True, "verified": False, "msg": "Token saved, but MFCentral PAN isn't configured — sync will still fail until that's set."}

    from api.services.mfcentral_token import fetch_via_token
    result = await fetch_via_token(pan, body.mobile, body.token, body.req_id)
    if not result["ok"]:
        await repo.delete_keys(db, person_id, "mfcentral", ["bearer_token", "req_id", "mobile"])
        logger.info("mfcentral_save_token: harvested token failed verification for person %s — %s", person_id, result["msg"])
        raise HTTPException(status_code=422, detail=f"MFCentral rejected this session: {result['msg']}")

    return {"ok": True, "verified": True}


@router.delete("/mfcentral")
async def mfcentral_disconnect(person_id: PersonID, db: DB):
    await repo.delete_connector(db, person_id, "mfcentral")
    return {"ok": True}
