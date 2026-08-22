#!/usr/bin/env python3
"""
Backfill sender + subject on email_messages rows recorded before migration 0009.

Re-fetches each message's From/Subject from Gmail (via the owning person's active
google connection) and updates the row in place. Does NOT change status or
re-run the matcher — it only enriches the ingest activity log so old rows
(especially 'skipped' parser misses) become debuggable.

Idempotent: only touches rows where sender IS NULL AND subject IS NULL.

Usage:
    DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos \
    ENCRYPTION_KEY=<fernet-key> \
    python scripts/backfill_email_message_headers.py
"""

import asyncio
import email
import email.policy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from api.core.database import AsyncSessionLocal  # noqa: E402
from api.repos import connections as repo  # noqa: E402
from api.services.email_ingest import build_client_for_connection  # noqa: E402


def _headers(raw: bytes) -> tuple[str, str]:
    try:
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        return msg.get("From", "") or "", msg.get("Subject", "") or ""
    except Exception:
        return "", ""


async def main() -> int:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("""
            SELECT em.id, em.gmail_msg_id, em.person_id
            FROM email_messages em
            WHERE em.sender IS NULL AND em.subject IS NULL
            ORDER BY em.processed_at DESC
        """))).mappings().all()

        if not rows:
            print("Nothing to backfill — all rows have sender/subject.")
            return 0

        # One GmailClient per person (use their active google connections).
        clients_by_person: dict = {}
        updated = failed = 0

        for r in rows:
            pid = r["person_id"]
            if pid not in clients_by_person:
                conns = [c for c in await repo.list_for_person(db, pid)
                         if c.provider == "google" and c.status == "active"]
                clients_by_person[pid] = [build_client_for_connection(c) for c in conns]

            raw = None
            for client in clients_by_person[pid]:
                raw = client.get_raw(r["gmail_msg_id"])
                if raw:
                    break
            if not raw:
                failed += 1
                continue

            sender, subject = _headers(raw)
            await db.execute(
                text("UPDATE email_messages SET sender = :s, subject = :j WHERE id = :id"),
                {"s": sender, "j": subject, "id": r["id"]},
            )
            updated += 1

        await db.commit()
        print(f"Backfilled {updated} row(s); {failed} could not be fetched.")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
