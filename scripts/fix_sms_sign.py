"""
One-off backfill: re-parse all SMS transactions and negate amounts for debits.

Transactions ingested before the sign fix was deployed have positive amounts
even for debits. This script:
  1. Fetches all source='sms' transactions with positive amounts.
  2. Re-parses description_raw through the SMS parser.
  3. For those where direction=='debit', negates amount and refreshes source_row_hash.
  4. Leaves credits (e.g. salary/incoming UPI) untouched.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/fix_sms_sign.py
  # or from VPS via make deploy-api + docker exec
"""

import asyncio
import hashlib
import os
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Late import so script runs from repo root
import sys
sys.path.insert(0, ".")
from api.models.transactions import Transaction
from parsers.sms_parser import parse_sms

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)


def _hash(account_id, txn_date, amount, description_raw):
    raw = f"{account_id}|{txn_date}|{amount}|{description_raw}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def run():
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        result = await session.execute(
            select(Transaction).where(
                Transaction.source == "sms",
                Transaction.amount > 0,
            )
        )
        rows = list(result.scalars())

    print(f"Found {len(rows)} SMS transactions with positive amounts")
    fixed = skipped = errors = 0

    async with Session() as session:
        for txn in rows:
            try:
                parsed = parse_sms(txn.description_raw, _fake_sender(txn.description_raw), datetime.now())
                if parsed is None:
                    print(f"  SKIP (no parse): {txn.id} — {txn.description_raw[:60]}")
                    skipped += 1
                    continue

                if parsed.direction != "debit":
                    print(f"  OK   (credit):   {txn.id}  +{txn.amount}  {txn.description_raw[:60]}")
                    skipped += 1
                    continue

                new_amount = -txn.amount
                new_hash = _hash(txn.account_id, txn.txn_date, new_amount, txn.description_raw)
                await session.execute(
                    update(Transaction)
                    .where(Transaction.id == txn.id)
                    .values(amount=new_amount, source_row_hash=new_hash)
                )
                print(f"  FIX  (debit):    {txn.id}  {txn.amount} → {new_amount}  {txn.description_raw[:60]}")
                fixed += 1
            except Exception as e:
                print(f"  ERR: {txn.id} — {e}")
                errors += 1

        await session.commit()

    print(f"\nDone: {fixed} fixed, {skipped} skipped, {errors} errors")


def _fake_sender(description_raw: str) -> str:
    t = description_raw.lower()
    if "hdfc" in t:
        return "VM-HDFCBK"
    if "axis" in t:
        return "VM-AXISBK"
    if "kotak" in t:
        return "VM-KOTAKB"
    return "UNKNOWN"


if __name__ == "__main__":
    asyncio.run(run())
