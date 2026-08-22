"""
Remove stale NACH-confirmation duplicate transactions.

Background: the Axis "NACH debit towards {merchant} for INR {amt} with UMRN {umrn}
… successfully processed" SMS is a redundant confirmation of a debit already
captured by the per-transaction "Debit INR … ACH-DR-{merchant}-{ref}" alert.
The parser used to insert a transaction from it with the UMRN stored as txn_ref.
The UMRN is a *mandate* id that repeats on every monthly auto-debit, so:
  - it can't dedup against the unique-ref ACH-DR alert (→ duplicate SIP row), and
  - as a txn_ref it Tier-0-merged every month's NACH SMS into ONE row
    (observation_count climbs while the real per-month debits live in the
    ACH-DR rows).

The parser now skips these messages (sms_parser pattern #7 → return None). This
script removes the rows already written before that fix: any transaction whose
stored txn_ref is the NACH UMRN extracted from its own description_raw.

FK children (splits, bills.paid_txn_id, holdings.linked_transaction_id, …) are
detected; if a target row has any, it is reported and SKIPPED rather than
silently orphaning a child — a UMRN-confirmation row should never have children.

DRY RUN by default. Pass --apply to delete.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/dedup_nach_umrn.py
  DATABASE_URL=... python scripts/dedup_nach_umrn.py --apply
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
from api.models.transactions import Transaction  # noqa: E402
from parsers.reference import extract_reference  # noqa: E402

_NON_UNIQUE = {"nach_umrn", "rd_ref"}


async def run(apply: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        fk_cols = [
            (r.table_name, r.column_name)
            for r in (await session.execute(text("""
                SELECT tc.table_name, kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                JOIN information_schema.constraint_column_usage ccu
                  ON tc.constraint_name = ccu.constraint_name
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND ccu.table_name = 'transactions' AND ccu.column_name = 'id'
            """))).all()
        ]

        rows = list((await session.execute(
            select(Transaction).where(Transaction.txn_ref.isnot(None))
        )).scalars())

        targets = []
        for t in rows:
            ref = extract_reference(t.description_raw)
            if ref and ref.type in _NON_UNIQUE and ref.normalized == t.txn_ref:
                targets.append(t)

        print(f"Found {len(targets)} stale UMRN/RD-keyed duplicate row(s):")
        deleted = skipped = 0
        for t in targets:
            children = []
            for tbl, col in fk_cols:
                n = await session.scalar(
                    text(f"SELECT count(*) FROM {tbl} WHERE {col} = :id"), {"id": t.id}
                )
                if n:
                    children.append((tbl, col, n))
            tag = "" if not children else f"  HAS CHILDREN {children} → SKIP"
            print(f"  [{t.source}] {t.txn_date} {t.amount} ref={t.txn_ref} "
                  f"obs={t.observation_count} | {t.description_raw[:50]!r}{tag}")
            if children:
                skipped += 1
                continue
            if apply:
                await session.delete(t)
            deleted += 1

        if apply:
            await session.commit()
            print(f"\nCommitted. Deleted {deleted}, skipped {skipped} (FK children).")
        else:
            print(f"\nDRY RUN — would delete {deleted}, skip {skipped}. "
                  f"Re-run with --apply to commit.")


if __name__ == "__main__":
    asyncio.run(run(apply="--apply" in sys.argv))
