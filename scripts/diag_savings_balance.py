"""
Re-process specific historical statement emails through the real production
pipeline (api.services.email_ingest.process_message) so their balance gets
captured into holding_valuations. Safe to re-run: transaction inserts are
idempotent (already-ingested rows just merge as no-ops); the only new writes
are the missing historical holding_valuations snapshots.
"""
import asyncio
from uuid import UUID

from api.core.database import AsyncSessionLocal
from api.repos import connections as conn_repo
from api.services.email_ingest import build_client_for_connection, process_message

PERSON_ID = UUID("511c34cf-4aa4-4b32-ae24-db1abf21b73f")

QUERIES = {
    "HDFC combined (all-time)": "from:hdfcbanksmartstatement@hdfcbank.bank.in",
    "Axis relationship (all-time)": "from:statements@axis.bank.in",
}


async def main():
    async with AsyncSessionLocal() as db:
        conns = await conn_repo.list_active_by_provider(db, "google")
        conns = [c for c in conns if c.person_id == PERSON_ID]
        if not conns:
            print("No active google connection for this person")
            return
        c = conns[0]
        client = build_client_for_connection(c)

        for label, query in QUERIES.items():
            print(f"\n=== {label} ===")
            ids = await client.list_new(query, max_results=20)
            if not ids:
                print("  no messages found")
                continue
            for msg_id in ids:
                status = await process_message(db, client, msg_id, PERSON_ID)
                await db.commit()
                print(f"  msg={msg_id} status={status}")


if __name__ == "__main__":
    asyncio.run(main())
