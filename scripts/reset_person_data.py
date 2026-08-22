#!/usr/bin/env python3
"""
Delete all financial data for a person (transactions, holdings, valuations).
The person profile is kept. Requires DATABASE_URL env var.

Usage:
    mise exec -- python scripts/reset_person_data.py --list
    mise exec -- python scripts/reset_person_data.py --person-id <uuid> --confirm
"""

import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
import os


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list",      action="store_true", help="List persons and row counts")
    ap.add_argument("--person-id", type=UUID,           help="Person UUID to reset")
    ap.add_argument("--confirm",   action="store_true", help="Required to actually delete")
    args = ap.parse_args()

    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        sys.exit("DATABASE_URL not set. Run via: mise exec -- python scripts/reset_person_data.py ...")

    engine = create_async_engine(db_url, echo=False)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        if args.list or not args.person_id:
            rows = await session.execute(text("""
                SELECT p.id, p.name,
                    (SELECT COUNT(*) FROM transactions t WHERE t.person_id = p.id) AS txns,
                    (SELECT COUNT(*) FROM holdings    h WHERE h.person_id = p.id) AS holdings
                FROM persons p ORDER BY p.name
            """))
            print(f"{'ID':38s}  {'Name':20s}  {'Txns':>6}  {'Holdings':>8}")
            print("-" * 80)
            for r in rows:
                print(f"{str(r.id):38s}  {r.name:20s}  {r.txns:>6}  {r.holdings:>8}")
            return

        pid = str(args.person_id)
        r = await session.execute(
            text("SELECT id, name FROM persons WHERE id = :pid"), {"pid": pid}
        )
        person = r.fetchone()
        if not person:
            sys.exit(f"Person {pid} not found")

        print(f"Target: {person.name} ({pid})")

        if not args.confirm:
            print("\nDry run — pass --confirm to actually delete. Rows that would be removed:")
            for label, sql in [
                ("transaction_splits", "SELECT COUNT(*) FROM transaction_splits WHERE transaction_id IN (SELECT id FROM transactions WHERE person_id = :pid)"),
                ("holding_flows",      "SELECT COUNT(*) FROM holding_flows WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)"),
                ("holding_valuations", "SELECT COUNT(*) FROM holding_valuations WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)"),
                ("transactions",       "SELECT COUNT(*) FROM transactions WHERE person_id = :pid"),
                ("holdings",           "SELECT COUNT(*) FROM holdings WHERE person_id = :pid"),
            ]:
                cnt = (await session.execute(text(sql), {"pid": pid})).scalar()
                print(f"  {label:25s}  {cnt:>6}")
            return

        deleted: dict[str, int] = {}
        for label, sql in [
            ("transaction_splits", "DELETE FROM transaction_splits WHERE transaction_id IN (SELECT id FROM transactions WHERE person_id = :pid)"),
            ("holding_flows",      "DELETE FROM holding_flows WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)"),
            ("holding_valuations", "DELETE FROM holding_valuations WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)"),
            ("transactions",       "DELETE FROM transactions WHERE person_id = :pid"),
            ("holdings",           "DELETE FROM holdings WHERE person_id = :pid"),
        ]:
            result = await session.execute(text(sql), {"pid": pid})
            deleted[label] = result.rowcount

        await session.commit()
        print("\nDeleted:")
        for label, cnt in deleted.items():
            print(f"  {label:25s}  {cnt:>6}")
        print(f"\nProfile '{person.name}' kept. All financial data removed.")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
