#!/usr/bin/env python3
"""
Backfill last4/amount/direction/txn_ref on ingest_events rows written before the
email_ingest fix that threads parsed fields through to record_event().

Root cause (fixed in api/services/email_ingest.py): _process_txn_alert() and
_process_statement_attachment() computed these fields internally but only
returned (status, txn_id, bank) — record_event() was called without them, so
every email-sourced unresolved_account row got last4=NULL. unknown-accounts'
query requires last4 IS NOT NULL, so affected accounts (e.g. an Amazon Pay
ICICI card) never surfaced as a suggestion on /accounts despite dozens of
ingest_events rows recording the failures.

Re-parses the stored raw_body (cleaned plain text, already trimmed to 4000
chars) + sender/subject/received_at via parsers.email_parser.parse_email() —
the same parser email_ingest.py uses, just fed the already-extracted body
instead of raw RFC822 bytes.

Idempotent: only touches channel='email' rows with last4 IS NULL AND raw_body
IS NOT NULL.

Usage:
    DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos \
    python scripts/backfill_ingest_events_email_fields.py [--apply]
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from api.core.database import AsyncSessionLocal  # noqa: E402
from parsers.email_parser import parse_email  # noqa: E402


async def main(apply: bool) -> int:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("""
            SELECT id, sender, subject, raw_body, received_at
            FROM ingest_events
            WHERE channel = 'email' AND last4 IS NULL AND raw_body IS NOT NULL
            ORDER BY processed_at DESC
        """))).mappings().all()

        if not rows:
            print("Nothing to backfill — no NULL-last4 email rows with a stored body.")
            return 0

        updated = unparseable = 0
        for r in rows:
            parsed = parse_email(r["raw_body"], r["sender"] or "", r["subject"] or "", r["received_at"])
            if parsed is None:
                unparseable += 1
                continue
            await db.execute(
                text("""
                    UPDATE ingest_events
                    SET last4 = :last4, amount = :amount, direction = :direction,
                        txn_ref = :txn_ref, bank = COALESCE(bank, :bank)
                    WHERE id = :id
                """),
                {
                    "last4": parsed.account_last4,
                    "amount": float(parsed.amount),
                    "direction": parsed.direction,
                    "txn_ref": parsed.txn_ref,
                    "bank": parsed.bank,
                    "id": r["id"],
                },
            )
            updated += 1

        if apply:
            await db.commit()
            print(f"Backfilled {updated} row(s); {unparseable} could not be re-parsed (body trimmed or unsupported bank).")
        else:
            await db.rollback()
            print(f"[DRY-RUN] Would backfill {updated} row(s); {unparseable} unparseable. Re-run with --apply to commit.")
        return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="Commit the backfill (default is dry-run)")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(main(apply=args.apply)))
