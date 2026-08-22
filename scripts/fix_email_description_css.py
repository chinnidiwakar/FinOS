"""
One-off backfill: strip embedded CSS / HTML from email transaction description_raw.

Some HDFC (and possibly other bank) emails embed @media CSS rules in their
text/plain MIME part. This leaked into description_raw before _clean_plain()
was added to extract_email_body().

Usage:
  python scripts/fix_email_description_css.py
  # or on VPS:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/fix_email_description_css.py
"""

import asyncio
import os
import sys

sys.path.insert(0, ".")

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from api.models.transactions import Transaction
from parsers.email_parser import _clean_plain

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)


async def run():
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        result = await session.execute(
            select(Transaction).where(Transaction.source == "email")
        )
        rows = list(result.scalars())

    print(f"Found {len(rows)} email transactions to check")
    fixed = skipped = 0

    async with Session() as session:
        for txn in rows:
            cleaned = _clean_plain(txn.description_raw)
            if cleaned == txn.description_raw:
                skipped += 1
                continue

            await session.execute(
                update(Transaction)
                .where(Transaction.id == txn.id)
                .values(description_raw=cleaned)
            )
            print(f"  FIX {txn.id}: {txn.description_raw[:80]!r}")
            print(f"       → {cleaned[:80]!r}")
            fixed += 1

        await session.commit()

    print(f"\nDone: {fixed} fixed, {skipped} already clean")


if __name__ == "__main__":
    asyncio.run(run())
