"""
Replay historical skipped/unresolved SMS rows from ingest_events.

Unlike email replay, no re-fetch is needed — the raw body is already stored
in ingest_events for all failure statuses (skipped, unresolved_account, error).

Usage:
    python scripts/replay_skipped_sms.py [--dry-run] [--limit N]

--dry-run  : parse and print; do not write to DB
--limit N  : max rows to process (default 500)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip())

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def replay(*, dry_run: bool, limit: int) -> None:
    from datetime import datetime
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from sqlalchemy.orm import sessionmaker

    from api.core.config import settings
    from api.models.holdings import Holding
    from api.services.account_resolver import resolve_account
    from api.services.categorization import apply_rules_to_txn
    from api.services.matcher import Candidate, match_or_insert
    from parsers.sms_parser import parse_sms

    engine = create_async_engine(settings.database_url, echo=False)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)  # type: ignore[call-overload]

    async with Session() as db:
        res = await db.execute(
            text("""
                SELECT id, person_id, sender, raw_body, received_at
                FROM ingest_events
                WHERE channel = 'sms'
                  AND status IN ('skipped', 'unresolved_account', 'error')
                  AND raw_body IS NOT NULL AND raw_body != ''
                ORDER BY received_at DESC
                LIMIT :lim
            """),
            {"lim": limit},
        )
        rows = res.mappings().all()
        logger.info("Found %d SMS rows to replay", len(rows))

        ok = skipped = errors = 0
        for row in rows:
            raw = row["raw_body"]
            sender = row["sender"] or ""
            received_at = row["received_at"] or datetime.utcnow()
            if isinstance(received_at, str):
                received_at = datetime.fromisoformat(received_at)

            parsed = parse_sms(raw, sender, received_at)
            if parsed is None:
                logger.debug("Still skipped: %s", raw[:60])
                skipped += 1
                continue

            if dry_run:
                logger.info(
                    "[DRY-RUN] %s %s last4=%s bank=%s ref=%s | %s",
                    parsed.direction, parsed.amount,
                    parsed.account_last4, parsed.bank, parsed.txn_ref,
                    raw[:60],
                )
                ok += 1
                continue

            account_id = await resolve_account(
                db, parsed.account_last4, parsed.account_kind,
                institution=parsed.bank if not parsed.account_last4 else None,
            )
            if account_id is None:
                logger.debug("Still unresolved: bank=%s last4=%s", parsed.bank, parsed.account_last4)
                errors += 1
                continue

            holding = await db.get(Holding, account_id)
            if not holding:
                errors += 1
                continue

            signed = -parsed.amount if parsed.direction == "debit" else parsed.amount
            candidate = Candidate(
                account_id=account_id,
                person_id=holding.person_id,
                txn_date=parsed.txn_date,
                amount=signed,
                description_raw=parsed.description_raw,
                source="sms",
                txn_type=parsed.txn_type,
                txn_ref=parsed.txn_ref,
                merchant_clean=parsed.merchant,
                txn_time=received_at.time(),
            )
            txn_id, status = await match_or_insert(db, candidate)
            await db.commit()

            if status == "inserted" and txn_id:
                try:
                    # Single-row scope — a batch replay of many skipped
                    # messages made the old full-person sweep's cost compound
                    # across the whole run, not just once.
                    await apply_rules_to_txn(db, txn_id, holding.person_id)
                except Exception:
                    pass
                try:
                    from api.services.bills import reconcile_bills
                    await reconcile_bills(db, holding.person_id)
                except Exception:
                    pass

            # Update the original ingest_events row
            await db.execute(
                text("""
                    UPDATE ingest_events
                    SET status = :status
                    WHERE id = :eid
                """),
                {"status": status, "eid": str(row["id"])},
            )
            await db.commit()

            logger.info("%s — %s %s bank=%s last4=%s ref=%s",
                        status, parsed.direction, parsed.amount,
                        parsed.bank, parsed.account_last4, parsed.txn_ref)
            ok += 1

    logger.info("Done: %d recovered, %d still-skipped/unresolved, %d errors", ok, skipped, errors)
    await engine.dispose()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=500)
    args = p.parse_args()
    asyncio.run(replay(dry_run=args.dry_run, limit=args.limit))


if __name__ == "__main__":
    main()
