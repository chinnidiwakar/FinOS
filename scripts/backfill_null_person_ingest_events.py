"""
One-off backfill: attribute legacy person_id=NULL rows in ingest_events to a
real person, then (separately, in api/routes/v1/ingest.py) the "OR person_id
IS NULL" clause is dropped from activity_log / unsupported_senders /
unknown_accounts so those rows stop being visible to every signed-up user.

person_id is NULL only for events recorded through the legacy global
SMS_INGEST_API_KEY path when no person context could be inferred (see
migration 0010's comment). Historically (pre per-user SMS tokens, added
2026-06-14) this was the only ingest path, so any such row predates
multi-person usage entirely.

Resolution, per row:
  1. If txn_id is set, use that transaction's person_id (deterministic —
     the row really did get matched to a specific person's account).
  2. Otherwise, use "the only person that existed as of processed_at" —
     i.e. every person's created_at <= processed_at AND no later person also
     qualifies... actually: exactly one person with created_at <= processed_at.
     If 0 or 2+ persons existed at that time, the row is left NULL and
     printed for manual review (never guess across a genuine multi-person
     ambiguity).

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/backfill_null_person_ingest_events.py
  # add --dry-run to preview without writing
"""

import asyncio
import os
import sys

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)

sys.path.insert(0, ".")
from api.models.persons import Person  # noqa: E402


async def run(dry_run: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        persons = list((await session.execute(select(Person))).scalars())
        persons_by_created = sorted(persons, key=lambda p: p.created_at)

        rows = (await session.execute(
            text("""
                SELECT id, txn_id, processed_at, channel, status, sender
                FROM ingest_events
                WHERE person_id IS NULL
                ORDER BY processed_at
            """)
        )).mappings().all()

        if not rows:
            print("No person_id=NULL ingest_events rows found. Nothing to do.")
            return

        via_txn = 0
        via_single_person = 0
        unresolved = []

        for r in rows:
            resolved_pid = None

            if r["txn_id"]:
                txn_pid = (await session.execute(
                    text("SELECT person_id FROM transactions WHERE id = :tid"),
                    {"tid": r["txn_id"]},
                )).scalar_one_or_none()
                if txn_pid:
                    resolved_pid = txn_pid
                    via_txn += 1

            if resolved_pid is None:
                candidates = [p for p in persons_by_created if p.created_at <= r["processed_at"]]
                if len(candidates) == 1:
                    resolved_pid = candidates[0].id
                    via_single_person += 1

            if resolved_pid is None:
                unresolved.append(r)
                continue

            print(f"  {r['channel']}/{r['status']} {r['sender']!r} @ {r['processed_at']} -> {resolved_pid}")
            if not dry_run:
                await session.execute(
                    text("UPDATE ingest_events SET person_id = :pid WHERE id = :id"),
                    {"pid": str(resolved_pid), "id": r["id"]},
                )

        print(
            f"\n{len(rows)} NULL-person row(s): {via_txn} resolved via txn_id, "
            f"{via_single_person} via single-person-existed-at-the-time, "
            f"{len(unresolved)} left unresolved (needs manual review)."
        )
        for r in unresolved:
            print(f"  UNRESOLVED: {r['id']} {r['channel']}/{r['status']} {r['sender']!r} @ {r['processed_at']}")

        if dry_run:
            print("Dry run — nothing written.")
            return

        await session.commit()
        print("Committed.")


if __name__ == "__main__":
    asyncio.run(run(dry_run="--dry-run" in sys.argv))
