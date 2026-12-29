"""
Daily automated sync of IndMoney US stock holdings — no Claude/LLM in the loop.

Refreshes the OAuth access_token from the connections table's encrypted
refresh_token immediately before each use (no access_token caching — daily
cadence makes that unnecessary), calls IndMoney's MCP server directly
(api/services/indmoney_mcp.py), then feeds the result through the existing
sync/indmoney_sync.py transformer unchanged. Shared by the scheduled cron job
(run_indmoney_networth_job) and the manual "Sync Now" button
(api/routes/v1/connections.py::sync_now).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from api.models.connections import Connection
from api.repos import connections as connections_repo
from api.services.connections import oauth
from api.services.connections.providers import PROVIDERS
from api.services.indmoney_mcp import fetch_us_stock_holdings
from sync.indmoney_sync import sync_indmoney_us_stocks

logger = logging.getLogger(__name__)

_PROVIDER = PROVIDERS["indmoney"]


async def sync_indmoney_connection(db: AsyncSession, conn: Connection) -> dict:
    """Refresh token, pull US-stock holdings, sync. Raises on failure — caller
    is responsible for status handling."""
    old_refresh_token = connections_repo.refresh_token_of(conn)
    tokens = await oauth.refresh_access_token(_PROVIDER, old_refresh_token)

    access_token = tokens.get("access_token")
    if not access_token:
        raise RuntimeError("indmoney token refresh returned no access_token")

    # Persist a rotated refresh_token IMMEDIATELY — before the MCP call or the
    # sync below, both of which can fail. IndMoney rotates the refresh_token
    # on every redemption; if a downstream step throws and we haven't saved
    # the new one yet, the connection is left pointing at an already-dead
    # token and needs a full reconnect. Confirmed live 2026-08-06: a parsing
    # bug in fetch_us_stock_holdings did exactly this on the first real run.
    new_refresh_token = tokens.get("refresh_token")
    if new_refresh_token and new_refresh_token != old_refresh_token:
        await connections_repo.upsert(
            db, person_id=conn.person_id, provider="indmoney",
            external_account="indmoney", refresh_token=new_refresh_token,
        )

    holdings = await fetch_us_stock_holdings(access_token)
    # A payload from one IndMoney connection cannot authoritatively speak for
    # holdings created by another connection for the same person, so only
    # reconcile when this is the person's sole IndMoney connection.
    conns = await connections_repo.list_for_person(db, conn.person_id)
    indmoney_conns = [c for c in conns if c.provider == "indmoney"]
    single_connection = len(indmoney_conns) <= 1
    return await sync_indmoney_us_stocks(
        db, conn.person_id, holdings, as_of=None, reconcile=single_connection
    )


async def run_indmoney_networth_job() -> None:
    from api.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        conns = await connections_repo.list_active_by_provider(db, "indmoney")
        for conn in conns:
            try:
                await sync_indmoney_connection(db, conn)
                await connections_repo.set_status(
                    db, conn, status="active", last_error=None,
                    last_synced_at=datetime.now(timezone.utc),
                )
            except Exception as e:  # noqa: BLE001 — isolate one bad connection
                logger.exception("indmoney_networth: connection %s failed", conn.id)
                try:
                    await db.rollback()
                except Exception:  # noqa: BLE001
                    pass
                await connections_repo.set_status(db, conn, status="error", last_error=str(e)[:500])
