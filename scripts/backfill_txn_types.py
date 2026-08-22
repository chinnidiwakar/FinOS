"""
One-off backfill: re-derive `txn_type` from each transaction's effective category.

Before this fix only "Transfer" and "Credit Card Payment" categories synced their
txn_type, so anything the LLM (or a statement) categorized as "Investments" stayed
txn_type=standard and leaked into Spend → Expenses. This script aligns every
existing row with `resolve_txn_type`, the single source of truth now used by the
rule engine, the LLM categorizer and the manual category edit endpoint.

It only touches rows whose derived type differs from the stored one, and never
changes amount/description/source_row_hash.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/backfill_txn_types.py
  # add --dry-run to preview without writing
"""

import asyncio
import os
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)

sys.path.insert(0, ".")
from api.models.transactions import Transaction  # noqa: E402
from api.schemas.transactions import resolve_txn_type  # noqa: E402


async def run(dry_run: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        rows = list((await session.execute(select(Transaction))).scalars())

        changed = 0
        for txn in rows:
            effective = txn.user_category or txn.category
            new_type = resolve_txn_type(effective, txn.txn_type)
            if new_type != txn.txn_type:
                print(
                    f"  {txn.txn_type.value:>12} → {new_type.value:<12} "
                    f"[{effective or '∅'}]  {txn.description_raw[:50]}"
                )
                txn.txn_type = new_type
                changed += 1

        print(f"\n{len(rows)} transactions scanned, {changed} need re-typing")
        if changed and not dry_run:
            await session.commit()
            print("Committed.")
        elif dry_run:
            print("Dry run — nothing written.")


if __name__ == "__main__":
    asyncio.run(run(dry_run="--dry-run" in sys.argv))
