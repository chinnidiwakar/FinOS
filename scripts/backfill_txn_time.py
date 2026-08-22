"""
One-off backfill: populate transactions.txn_time from existing ingest_events.

txn_time was added in migration 0017 to capture the precise time-of-day a
payment happened, sourced from the SMS/email's arrival timestamp (statements
are date-only and never carry one). New ingest goes through matcher.py and
sets it automatically — this script back-fills *historical* rows that were
already ingested before the column existed, using the timestamp already
recorded on ingest_events (linked via ingest_events.txn_id), so nothing needs
to be re-ingested. See CLAUDE.md's 2026-06-25 entry.

For transactions matched by more than one ingest event (e.g. an SMS then a
later email/statement confirmation), the earliest event's time is used — it's
closest to the real moment of payment.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/backfill_txn_time.py
  # add --dry-run to preview the count without writing
"""

import asyncio
import os
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)

_COUNT_SQL = text("""
    WITH earliest AS (
        SELECT DISTINCT ON (txn_id) txn_id, received_at
        FROM ingest_events
        WHERE txn_id IS NOT NULL AND channel IN ('sms', 'email')
        ORDER BY txn_id, received_at ASC
    )
    SELECT count(*)
    FROM transactions t
    JOIN earliest ON earliest.txn_id = t.id
    WHERE t.txn_time IS NULL
""")

_UPDATE_SQL = text("""
    WITH earliest AS (
        SELECT DISTINCT ON (txn_id) txn_id, received_at
        FROM ingest_events
        WHERE txn_id IS NOT NULL AND channel IN ('sms', 'email')
        ORDER BY txn_id, received_at ASC
    )
    UPDATE transactions t
    SET txn_time = earliest.received_at::time
    FROM earliest
    WHERE earliest.txn_id = t.id AND t.txn_time IS NULL
""")


async def run(dry_run: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        count = (await session.execute(_COUNT_SQL)).scalar_one()
        print(f"{count} transaction(s) eligible for txn_time backfill")

        if dry_run:
            print("Dry run — nothing written.")
            return

        if count == 0:
            return

        await session.execute(_UPDATE_SQL)
        await session.commit()
        print(f"Backfilled txn_time on {count} transaction(s).")


if __name__ == "__main__":
    asyncio.run(run(dry_run="--dry-run" in sys.argv))
