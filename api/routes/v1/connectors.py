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

import json
import logging
import secrets
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import text

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.repos import connector_settings as repo

logger = logging.getLogger(__name__)
router = APIRouter()

_GROWW_KEYS = ["totp_token", "totp_secret"]
_MFCENTRAL_KEYS = ["pan"]
_ZERODHA_KEYS = ["api_key", "api_secret"]
_ZERODHA_STATE_TTL = 600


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
        if result.get("transient"):
            logger.warning(
                "mfcentral_save_token: verification temporarily failed for person %s — %s",
                person_id, result["msg"],
            )
            raise HTTPException(
                status_code=503,
                detail=f"Could not reach MFCentral to verify this session — try again ({result['msg']})",
            )
        await repo.delete_keys(db, person_id, "mfcentral", ["bearer_token", "req_id", "mobile"])
        logger.info("mfcentral_save_token: harvested token failed verification for person %s — %s", person_id, result["msg"])
        raise HTTPException(status_code=422, detail=f"MFCentral rejected this session: {result['msg']}")

    return {"ok": True, "verified": True}


@router.delete("/mfcentral")
async def mfcentral_disconnect(person_id: PersonID, db: DB):
    await repo.delete_connector(db, person_id, "mfcentral")
    return {"ok": True}


# ── Zerodha (Kite Connect) ──────────────────────────────────────────────────

class ZerodhaStatus(BaseModel):
    configured: bool
    token_connected: bool = False
    last_synced_at: str | None = None
    holdings_count: int = 0


class ZerodhaCredentials(BaseModel):
    api_key: str
    api_secret: str


class ZerodhaSyncResult(BaseModel):
    created: int
    updated: int
    skipped: int
    stocks_count: int = 0
    mf_count: int = 0
    as_of: str
    total_invested: float
    total_current: float
    total_pnl: float


@router.get("/zerodha", response_model=ZerodhaStatus)
async def zerodha_status(person_id: PersonID, db: DB):
    configured = await repo.is_configured(db, person_id, "zerodha", _ZERODHA_KEYS)
    if not configured:
        return ZerodhaStatus(configured=False)
    token_connected = bool(await repo.get(db, person_id, "zerodha", "access_token"))
    return ZerodhaStatus(
        configured=True,
        token_connected=token_connected,
        last_synced_at=await _last_synced(db, person_id, "zerodha"),
        holdings_count=await _holdings_count(db, person_id, ["stock", "etf", "mutual_fund"]),
    )


@router.put("/zerodha", response_model=ZerodhaStatus)
async def zerodha_save(body: ZerodhaCredentials, person_id: PersonID, db: DB):
    await repo.set_many(db, person_id, "zerodha", {
        "api_key": body.api_key.strip(),
        "api_secret": body.api_secret.strip(),
    })
    token_connected = bool(await repo.get(db, person_id, "zerodha", "access_token"))
    return ZerodhaStatus(
        configured=True,
        token_connected=token_connected,
        last_synced_at=await _last_synced(db, person_id, "zerodha"),
        holdings_count=await _holdings_count(db, person_id, ["stock", "etf", "mutual_fund"]),
    )


def _zerodha_redirect_base(client: str) -> str:
    if client == "mobile":
        return "finsure://connections"
    return f"{settings.public_base_url}/connections"


@router.get("/zerodha/login-url")
async def zerodha_login_url(person_id: PersonID, db: DB, client: str | None = None):
    api_key = await repo.get(db, person_id, "zerodha", "api_key")
    if not api_key:
        raise HTTPException(status_code=400, detail="Zerodha API key not configured")
    from api.core.redis import get_redis
    from sync.zerodha_sync import build_login_url

    state = secrets.token_urlsafe(24)
    redis = await get_redis()
    payload = json.dumps({
        "person_id": str(person_id),
        "client": "mobile" if client == "mobile" else "web",
    })
    await redis.setex(f"finos:zerodha_state:{state}", _ZERODHA_STATE_TTL, payload)
    return {"url": build_login_url(api_key, state)}


@router.get("/zerodha/callback")
async def zerodha_callback(
    db: DB,
    request_token: str | None = None,
    status: str | None = None,
    state: str | None = None,
):
    client = "web"
    person_id: UUID | None = None
    if state:
        from api.core.redis import get_redis

        redis = await get_redis()
        raw = await redis.getdel(f"finos:zerodha_state:{state}")
        if raw:
            decoded = raw.decode() if isinstance(raw, bytes) else raw
            if decoded.startswith("{"):
                blob = json.loads(decoded)
                person_id = UUID(blob["person_id"])
                if blob.get("client") == "mobile":
                    client = "mobile"
            else:
                # Backwards compatibility for plain UUID entries created before client tracking.
                person_id = UUID(decoded)

    target = _zerodha_redirect_base(client)
    if status != "success" or not request_token:
        return RedirectResponse(f"{target}?error=access_denied")
    if not state or person_id is None:
        return RedirectResponse(f"{target}?error=expired_state")

    from sync.zerodha_sync import exchange_request_token

    api_key = await repo.get(db, person_id, "zerodha", "api_key")
    api_secret = await repo.get(db, person_id, "zerodha", "api_secret")
    if not api_key or not api_secret:
        return RedirectResponse(f"{target}?error=token_exchange_failed")

    try:
        data = await exchange_request_token(api_key, api_secret, request_token)
        await repo.set_many(db, person_id, "zerodha", {
            "access_token": data["access_token"],
        })
    except Exception:
        logger.exception("zerodha_callback: token exchange failed for person %s", person_id)
        return RedirectResponse(f"{target}?error=token_exchange_failed")

    return RedirectResponse(f"{target}?connected=zerodha")


@router.post("/zerodha/sync", response_model=ZerodhaSyncResult)
async def zerodha_sync(person_id: PersonID, db: DB):
    from sync.zerodha_sync import ZerodhaTokenExpiredError, sync_zerodha

    try:
        result = await sync_zerodha(db, person_id)
    except ZerodhaTokenExpiredError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("zerodha_sync: failed for person %s", person_id)
        raise HTTPException(status_code=502, detail=f"Zerodha sync failed: {e}")
    return ZerodhaSyncResult(**result)


@router.delete("/zerodha")
async def zerodha_disconnect(person_id: PersonID, db: DB):
    await repo.delete_connector(db, person_id, "zerodha")
    return {"ok": True}
