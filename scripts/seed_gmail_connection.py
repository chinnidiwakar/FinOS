#!/usr/bin/env python3
"""
One-time migration of the legacy global Gmail credentials into a per-profile
connection row, so email ingestion keeps running after the switch to the
connections framework (api/services/email_ingest.py).

Reads GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET / GMAIL_REFRESH_TOKEN / GMAIL_USER
from settings and inserts an active google connection for the oldest person
(Arun) with auto_sync=true. Idempotent — skips if a google connection for that
mailbox already exists.

IMPORTANT — refresh tokens are tied to the OAuth client that issued them. The
legacy GMAIL_* token was issued by a *Desktop* OAuth client. The web Connect
flow needs a *Web application* client (GOOGLE_OAUTH_CLIENT_ID/SECRET). If those
differ, this seeded token will fail to refresh and the connection will flip to
status='error' — just click "Connect" once in the UI to re-issue a web token.
This seed is a stopgap that preserves the auto_sync preference and avoids a gap.

Usage:
    DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos \
    ENCRYPTION_KEY=<fernet-key> \
    python scripts/seed_gmail_connection.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from api.core.config import settings  # noqa: E402
from api.core.database import AsyncSessionLocal  # noqa: E402
from api.models.persons import Person  # noqa: E402
from api.repos import connections as repo  # noqa: E402


async def main() -> int:
    if not settings.gmail_refresh_token:
        print("No GMAIL_REFRESH_TOKEN set — nothing to seed.")
        return 0
    if not settings.encryption_key:
        print("ERROR: ENCRYPTION_KEY must be set to encrypt the token.")
        return 2

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Person).order_by(Person.created_at).limit(1))
        person = res.scalar_one_or_none()
        if person is None:
            print("No person found — nothing to seed.")
            return 1

        external = settings.gmail_user or None
        existing = await repo.list_for_person(db, person.id)
        if any(c.provider == "google" and c.external_account == external for c in existing):
            print(f"Connection for google/{external} already exists — skipping.")
            return 0

        conn = await repo.upsert(
            db,
            person_id=person.id,
            provider="google",
            external_account=external,
            refresh_token=settings.gmail_refresh_token,
            scopes="https://www.googleapis.com/auth/gmail.modify",
        )
        print(f"Seeded google connection {conn.id} for {person.name} ({external}).")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
