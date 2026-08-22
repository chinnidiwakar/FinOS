"""
Statement-secrets repository — the single encrypt/decrypt boundary for PDF
unlock data (DOB, name-on-card, explicit password overrides).

Callers pass and receive plaintext values; Fernet stays in this module.
All operations are person_id-scoped (CLAUDE.md rule 4).
"""

from __future__ import annotations

import json
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from api.core.crypto import decrypt, encrypt
from api.models.statement_secrets import StatementSecrets


async def _get_row(db: AsyncSession, person_id: UUID) -> StatementSecrets | None:
    return await db.get(StatementSecrets, person_id)


async def _ensure_row(db: AsyncSession, person_id: UUID) -> StatementSecrets:
    row = await _get_row(db, person_id)
    if row is None:
        row = StatementSecrets(person_id=person_id)
        db.add(row)
    return row


# ── DOB ──────────────────────────────────────────────────────────────────────

async def get_dob(db: AsyncSession, person_id: UUID) -> date | None:
    """Return the person's stored DOB, or None if not set."""
    row = await _get_row(db, person_id)
    if row is None or not row.dob_enc:
        return None
    try:
        return date.fromisoformat(decrypt(row.dob_enc))
    except Exception:
        return None


async def set_dob(db: AsyncSession, person_id: UUID, dob: date) -> None:
    """Encrypt and store the person's DOB."""
    row = await _ensure_row(db, person_id)
    row.dob_enc = encrypt(dob.isoformat())
    await db.flush()


async def has_dob(db: AsyncSession, person_id: UUID) -> bool:
    row = await _get_row(db, person_id)
    return bool(row and row.dob_enc)


# ── Per-holding overrides ────────────────────────────────────────────────────

def _load_overrides(row: StatementSecrets) -> dict:
    if not row.overrides_enc:
        return {}
    try:
        return json.loads(decrypt(row.overrides_enc))
    except Exception:
        return {}


def _save_overrides(row: StatementSecrets, overrides: dict) -> None:
    row.overrides_enc = encrypt(json.dumps(overrides)) if overrides else None


async def get_override(
    db: AsyncSession, person_id: UUID, holding_id: UUID
) -> dict:
    """
    Return per-holding override dict (may be empty).
    Keys: "name_on_card" (str | None), "password" (str | None).
    """
    row = await _get_row(db, person_id)
    if row is None:
        return {}
    overrides = _load_overrides(row)
    return overrides.get(str(holding_id), {})


async def set_override(
    db: AsyncSession,
    person_id: UUID,
    holding_id: UUID,
    *,
    name_on_card: str | None = None,
    password: str | None = None,
) -> None:
    """
    Set per-holding override fields. Pass None to a field to clear it.
    Omitting a kwarg leaves its current value unchanged.
    """
    row = await _ensure_row(db, person_id)
    overrides = _load_overrides(row)
    key = str(holding_id)
    entry = overrides.get(key, {})

    if name_on_card is not None:
        entry["name_on_card"] = name_on_card
    elif "name_on_card" in entry and name_on_card is None:
        # caller explicitly passed None → clear it
        entry.pop("name_on_card", None)

    if password is not None:
        entry["password"] = password
    elif "password" in entry and password is None:
        entry.pop("password", None)

    if entry:
        overrides[key] = entry
    else:
        overrides.pop(key, None)

    _save_overrides(row, overrides)
    await db.flush()


async def clear_override(
    db: AsyncSession, person_id: UUID, holding_id: UUID
) -> None:
    """Remove all override fields for a holding."""
    row = await _get_row(db, person_id)
    if row is None:
        return
    overrides = _load_overrides(row)
    overrides.pop(str(holding_id), None)
    _save_overrides(row, overrides)
    await db.flush()


async def has_any_secrets(db: AsyncSession, person_id: UUID) -> dict:
    """Return a 'set/not-set' flags dict — never raw values."""
    row = await _get_row(db, person_id)
    return {
        "dob_set": bool(row and row.dob_enc),
        "overrides_count": len(_load_overrides(row)) if row else 0,
    }
