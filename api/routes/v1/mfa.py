"""TOTP MFA routes (#12): setup, enable, disable, status, and login challenge verification."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timezone
from uuid import UUID

import pyotp
from cryptography.fernet import Fernet
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select

from api.core.config import settings
from api.core.deps import DB
from api.core.redis import get_redis
from api.core.session import create_session
from api.models.persons import Person
from api.models.sure_advanced import UserMfa
from api.routes.v1.auth import PersonInfo, _load_session_person, _set_session_cookie

router = APIRouter()
_limiter = Limiter(key_func=get_remote_address)

MFA_CHALLENGE_PREFIX = "mfa_challenge:"
MFA_CHALLENGE_TTL = 300  # 5 minutes


def _mfa_fernet() -> Fernet:
    """Use ENCRYPTION_KEY if configured, otherwise derive a stable Fernet key from SECRET_KEY."""
    if settings.encryption_key:
        raw = settings.encryption_key.encode() if isinstance(settings.encryption_key, str) else settings.encryption_key
        return Fernet(raw)
    digest = hashlib.sha256(f"finsure-mfa:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_mfa_secret(secret: str) -> str:
    return _mfa_fernet().encrypt(secret.encode()).decode()


def decrypt_mfa_secret(token: str) -> str:
    return _mfa_fernet().decrypt(token.encode()).decode()


def _hash_code(code: str) -> str:
    normalized = code.strip().replace("-", "").replace(" ", "").upper()
    return hashlib.sha256(normalized.encode()).hexdigest()


def generate_backup_codes(count: int = 8) -> tuple[list[str], list[str]]:
    plain: list[str] = []
    hashed: list[str] = []
    for _ in range(count):
        raw = secrets.token_hex(4).upper()
        formatted = f"{raw[:4]}-{raw[4:]}"
        plain.append(formatted)
        hashed.append(_hash_code(formatted))
    return plain, hashed


def verify_totp_or_backup(secret: str, backup_hashes: list[str], code: str) -> tuple[bool, list[str]]:
    """Verify a 6-digit TOTP code or consume a single-use backup code."""
    cleaned = code.strip().replace(" ", "")
    if cleaned.isdigit() and len(cleaned) == 6:
        if pyotp.TOTP(secret).verify(cleaned, valid_window=1):
            return True, backup_hashes
    digest = _hash_code(code)
    for idx, existing in enumerate(backup_hashes):
        if secrets.compare_digest(existing, digest):
            remaining = [h for i, h in enumerate(backup_hashes) if i != idx]
            return True, remaining
    return False, backup_hashes


# ── Schemas ──────────────────────────────────────────────────────────────────

class MfaStatusResponse(BaseModel):
    enabled: bool
    backup_codes_remaining: int
    enabled_at: datetime | None = None


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    issuer: str = "FinSure"


class MfaCodeRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=32)


class MfaEnableResponse(BaseModel):
    enabled: bool
    backup_codes: list[str]


class MfaVerifyLoginRequest(BaseModel):
    challenge_token: str = Field(..., min_length=10, max_length=128)
    code: str = Field(..., min_length=6, max_length=32)


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/status", response_model=MfaStatusResponse)
async def mfa_status(request: Request, db: DB):
    person = await _load_session_person(request, db)
    if not person:
        raise HTTPException(status_code=401, detail="Authentication required")
    row = (await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))).scalar_one_or_none()
    if not row:
        return MfaStatusResponse(enabled=False, backup_codes_remaining=0, enabled_at=None)
    return MfaStatusResponse(
        enabled=row.is_enabled,
        backup_codes_remaining=len(row.backup_codes_hash or []),
        enabled_at=row.enabled_at,
    )


@router.post("/setup", response_model=MfaSetupResponse)
async def mfa_setup(request: Request, db: DB):
    person = await _load_session_person(request, db)
    if not person:
        raise HTTPException(status_code=401, detail="Authentication required")
    existing = (await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))).scalar_one_or_none()
    if existing and existing.is_enabled:
        raise HTTPException(status_code=400, detail="MFA is already enabled. Disable it first to reset.")

    secret = pyotp.random_base32()
    enc = encrypt_mfa_secret(secret)
    if existing:
        existing.secret_encrypted = enc
        existing.is_enabled = False
        existing.backup_codes_hash = []
        existing.enabled_at = None
    else:
        db.add(UserMfa(person_id=person.id, secret_encrypted=enc, is_enabled=False, backup_codes_hash=[]))
    await db.commit()

    account_label = person.email or person.name
    uri = pyotp.TOTP(secret).provisioning_uri(name=account_label, issuer_name="FinSure")
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/enable", response_model=MfaEnableResponse)
async def mfa_enable(body: MfaCodeRequest, request: Request, db: DB):
    person = await _load_session_person(request, db)
    if not person:
        raise HTTPException(status_code=401, detail="Authentication required")
    row = (await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=400, detail="Run MFA setup first")
    if row.is_enabled:
        raise HTTPException(status_code=400, detail="MFA is already enabled")

    secret = decrypt_mfa_secret(row.secret_encrypted)
    cleaned = body.code.strip().replace(" ", "")
    if not (cleaned.isdigit() and len(cleaned) == 6 and pyotp.TOTP(secret).verify(cleaned, valid_window=1)):
        raise HTTPException(status_code=400, detail="Invalid 6-digit verification code")

    plain_codes, hashed_codes = generate_backup_codes(8)
    row.is_enabled = True
    row.backup_codes_hash = hashed_codes
    row.enabled_at = datetime.now(timezone.utc)
    await db.commit()
    return MfaEnableResponse(enabled=True, backup_codes=plain_codes)


@router.post("/disable")
async def mfa_disable(body: MfaCodeRequest, request: Request, db: DB):
    person = await _load_session_person(request, db)
    if not person:
        raise HTTPException(status_code=401, detail="Authentication required")
    row = (await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))).scalar_one_or_none()
    if not row or not row.is_enabled:
        raise HTTPException(status_code=400, detail="MFA is not enabled")

    secret = decrypt_mfa_secret(row.secret_encrypted)
    ok, _ = verify_totp_or_backup(secret, list(row.backup_codes_hash or []), body.code)
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid authenticator or recovery code")

    row.is_enabled = False
    row.backup_codes_hash = []
    row.enabled_at = None
    await db.commit()
    return {"enabled": False}


@router.post("/verify-login", response_model=PersonInfo)
@_limiter.limit("10/minute")
async def mfa_verify_login(body: MfaVerifyLoginRequest, request: Request, response: Response, db: DB):
    redis = await get_redis()
    key = f"{MFA_CHALLENGE_PREFIX}{body.challenge_token}"
    pid_raw = await redis.get(key)
    if not pid_raw:
        raise HTTPException(status_code=401, detail="MFA challenge expired. Please sign in again.")

    pid = UUID(pid_raw.decode() if isinstance(pid_raw, bytes) else str(pid_raw))
    person = (await db.execute(select(Person).where(Person.id == pid))).scalar_one_or_none()
    row = (await db.execute(select(UserMfa).where(UserMfa.person_id == pid))).scalar_one_or_none()
    if not person or not person.is_active or not row or not row.is_enabled:
        raise HTTPException(status_code=401, detail="Invalid MFA session")

    secret = decrypt_mfa_secret(row.secret_encrypted)
    ok, remaining = verify_totp_or_backup(secret, list(row.backup_codes_hash or []), body.code)
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid 6-digit code or recovery code")

    if len(remaining) != len(row.backup_codes_hash or []):
        row.backup_codes_hash = remaining
        await db.commit()

    await redis.delete(key)
    token = await create_session(redis, person.id)
    _set_session_cookie(response, token, request)
    return PersonInfo(
        id=str(person.id),
        name=person.name,
        email=person.email,
        role=person.role,
        is_active=person.is_active,
        mfa_enabled=True,
    )
