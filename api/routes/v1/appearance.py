"""
Household appearance policy.

GET is public so login screens can apply the admin theme policy before a
session exists. PATCH is admin-only and persists in `app_settings`.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.deps import DB, AdminPerson
from api.models.invites import AppSetting
from api.schemas.appearance import AppearanceSettingsRead, AppearanceSettingsUpdate

router = APIRouter()

_THEME_SWITCHING_KEY = "theme_switching_enabled"


async def is_theme_switching_enabled(db: AsyncSession) -> bool:
    """Returns True unless an admin explicitly flipped the setting off."""
    row = await db.execute(select(AppSetting.value).where(AppSetting.key == _THEME_SWITCHING_KEY))
    val = row.scalar_one_or_none()
    if val is None:
        return True
    return val.strip().lower() not in ("false", "0", "no", "off")


@router.get("", response_model=AppearanceSettingsRead)
async def get_appearance_settings(db: DB):
    return AppearanceSettingsRead(
        theme_switching_enabled=await is_theme_switching_enabled(db),
    )


@router.patch("", response_model=AppearanceSettingsRead)
async def update_appearance_settings(body: AppearanceSettingsUpdate, _admin: AdminPerson, db: DB):
    value = "true" if body.theme_switching_enabled else "false"
    stmt = (
        pg_insert(AppSetting)
        .values(key=_THEME_SWITCHING_KEY, value=value)
        .on_conflict_do_update(index_elements=[AppSetting.key], set_={"value": value})
    )
    await db.execute(stmt)
    await db.commit()
    return AppearanceSettingsRead(theme_switching_enabled=body.theme_switching_enabled)
