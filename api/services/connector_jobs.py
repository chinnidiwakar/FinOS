"""
Scheduled connector jobs:

  groww_sync_job     — daily at 16:05 IST (10:35 UTC) — after NSE/BSE close
  mfcentral_sync_job — daily at 07:00 IST (01:30 UTC) — sign in, capture the
                        live portfolio JSON, parse, upsert MF holdings

MFCentral ended up as one shot, not the two-phase async design an earlier
attempt required — see api/services/mfcentral_token.py's docstring for why
(short version: the thing actually being synced is a live JSON API
response, not a generated PDF, so there's nothing to wait on). No browser
automation either (dropped 2026-08-06) — sync_mfcentral() uses only a
mobile-harvested Bearer token.

MFCentral is now the *only* mutual fund sync path (2026-08-07) — the CAMS
CAS email/manual-upload ingestion and the AMFI NAV repricing job were both
retired the same day, after a 2-month-stale forwarded CAMS email got
reprocessed by a deploy's backfill step and silently overwrote current
holdings with outdated units/values (no staleness guard existed on that
path). See CLAUDE.md 2026-08-07.

Wrapped in per-person try/except so one failure doesn't abort the rest.
"""

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


async def _person_ids_with_connector(session: AsyncSession, connector: str, required_keys: list[str]) -> list:
    """Return person_ids that have all required_keys stored for a connector."""
    r = await session.execute(
        text("""
            SELECT person_id
            FROM connector_settings
            WHERE connector = :c AND key = ANY(:keys)
            GROUP BY person_id
            HAVING COUNT(DISTINCT key) >= :n
        """),
        {"c": connector, "keys": required_keys, "n": len(required_keys)},
    )
    return [row.person_id for row in r.fetchall()]


async def run_groww_sync_job() -> None:
    """Sync Groww equity holdings for all configured persons."""
    from api.repos.connector_settings import get as get_setting
    from sync.groww_api_sync import sync_groww_api

    async with AsyncSessionLocal() as session:
        person_ids = await _person_ids_with_connector(session, "groww", ["totp_token", "totp_secret"])

    if not person_ids:
        return

    logger.info("groww_sync_job: syncing %d person(s)", len(person_ids))
    for pid in person_ids:
        try:
            async with AsyncSessionLocal() as session:
                token  = await get_setting(session, pid, "groww", "totp_token")
                secret = await get_setting(session, pid, "groww", "totp_secret")
                if not token or not secret:
                    continue
                result = await sync_groww_api(session, pid, token, secret)
                logger.info(
                    "groww_sync_job: person=%s created=%d updated=%d holdings=%d",
                    pid, result["created"], result["updated"],
                    result["created"] + result["updated"],
                )
        except Exception:
            logger.exception("groww_sync_job: failed for person %s", pid)


async def run_mfcentral_sync_job() -> None:
    """Sync MF holdings for all mfcentral-configured persons: call the live
    portfolio JSON endpoint (services.mfcentral.com/user/getportfolio — see
    api/services/mfcentral_token.py for why this replaced two earlier
    PDF-based attempts) with the stored Bearer token, parse, and upsert
    holdings."""
    from sync.mfcentral_sync import sync_mfcentral

    async with AsyncSessionLocal() as session:
        person_ids = await _person_ids_with_connector(
            session, "mfcentral", ["pan", "bearer_token", "req_id", "mobile"]
        )

    if not person_ids:
        return

    logger.info("mfcentral_sync_job: syncing %d person(s)", len(person_ids))
    for pid in person_ids:
        try:
            async with AsyncSessionLocal() as session:
                result = await sync_mfcentral(session, pid)
                if result["ok"]:
                    logger.info(
                        "mfcentral_sync_job: person=%s created=%d updated=%d",
                        pid, result["created"], result["updated"],
                    )
                else:
                    logger.error("mfcentral_sync_job: failed for person %s — %s", pid, result["msg"])
        except Exception:
            logger.exception("mfcentral_sync_job: failed for person %s", pid)


async def run_zerodha_sync_job() -> None:
    """Sync Zerodha stocks/ETFs and Coin MFs for persons with an active Kite access_token."""
    from sync.zerodha_sync import ZerodhaTokenExpiredError, sync_zerodha

    async with AsyncSessionLocal() as session:
        person_ids = await _person_ids_with_connector(
            session, "zerodha", ["api_key", "api_secret", "access_token"]
        )

    if not person_ids:
        return

    logger.info("zerodha_sync_job: syncing %d person(s)", len(person_ids))
    for pid in person_ids:
        try:
            async with AsyncSessionLocal() as session:
                result = await sync_zerodha(session, pid)
                logger.info(
                    "zerodha_sync_job: person=%s stocks=%d mf=%d created=%d updated=%d",
                    pid, result["stocks_count"], result["mf_count"],
                    result["created"], result["updated"],
                )
        except ZerodhaTokenExpiredError:
            logger.info("zerodha_sync_job: access_token expired for person %s (cleared; user reconnect required)", pid)
        except Exception:
            logger.exception("zerodha_sync_job: failed for person %s", pid)


