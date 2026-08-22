"""
One-time backfill: ingest historical wallet SMS (Pluxee, Amazon Pay Balance,
Airtel Wallet) that predate the wallet parsers/sender allowlist and so were
never forwarded by the Android app at all — unlike scripts/replay_skipped_sms.py,
these have no existing ingest_events row to replay from.

Input is a JSON file: [{"sender": str, "body": str, "received_at": ISO8601}, ...]
pulled directly from the device's SMS history. The target person's wallet
holdings (Pluxee/Amazon Pay/Airtel) must already exist before running this —
account_resolver refuses to guess and every row would come back unresolved.

Usage:
    python scripts/backfill_wallet_sms.py <path-to-json> [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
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


async def backfill(*, path: str, dry_run: bool) -> None:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from api.core.config import settings
    from api.models.holdings import Holding
    from api.repos.holdings import upsert_holding_valuation
    from api.services.account_resolver import resolve_account
    from api.services.bills import reconcile_bills
    from api.services.categorization import apply_rules_to_txn
    from api.services.ingest_log import record_event
    from api.services.matcher import Candidate, match_or_insert
    from parsers.sms_parser import parse_sms

    rows = json.loads(Path(path).read_text())
    logger.info("Loaded %d historical SMS to backfill", len(rows))

    engine = create_async_engine(settings.database_url, echo=False)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)  # type: ignore[call-overload]

    inserted = merged = duplicate = unresolved = unparsed = 0

    async with Session() as db:
        for row in rows:
            sender = row["sender"]
            body = row["body"]
            received_at = datetime.fromisoformat(row["received_at"])

            parsed = parse_sms(body, sender, received_at)
            if parsed is None:
                unparsed += 1
                logger.warning("Did not parse: sender=%s | %s", sender, body[:80])
                continue

            if dry_run:
                logger.info(
                    "[DRY-RUN] %s %s %s bank=%s last4=%r merchant=%r bal=%s | %s",
                    parsed.txn_date, parsed.direction, parsed.amount,
                    parsed.bank, parsed.account_last4, parsed.merchant,
                    parsed.available_balance, body[:70],
                )
                continue

            account_id = await resolve_account(
                db, parsed.account_last4, parsed.account_kind,
                institution=parsed.bank if not parsed.account_last4 else None,
            )
            if account_id is None:
                unresolved += 1
                logger.warning(
                    "Unresolved: bank=%s last4=%r kind=%s | %s",
                    parsed.bank, parsed.account_last4, parsed.account_kind, body[:70],
                )
                await record_event(
                    db, channel="sms", status="unresolved_account", sender=sender,
                    raw_body=body, bank=parsed.bank, last4=parsed.account_last4,
                    amount=parsed.amount, direction=parsed.direction, received_at=received_at,
                )
                await db.commit()
                continue

            holding = await db.get(Holding, account_id)
            person_id = holding.person_id

            signed_amount = -parsed.amount if parsed.direction == "debit" else parsed.amount
            candidate = Candidate(
                account_id=account_id,
                person_id=person_id,
                txn_date=parsed.txn_date,
                amount=signed_amount,
                description_raw=parsed.description_raw,
                source="sms",
                txn_type=parsed.txn_type,
                txn_ref=parsed.txn_ref,
                merchant_clean=parsed.merchant,
                txn_time=received_at.time(),
            )
            txn_id, status = await match_or_insert(db, candidate)

            if parsed.available_balance is not None and parsed.account_kind in ("savings", "wallet"):
                await upsert_holding_valuation(
                    db, holding.id, parsed.txn_date, parsed.available_balance, source="sms"
                )

            await db.commit()

            if status == "inserted":
                inserted += 1
                if txn_id:
                    try:
                        await apply_rules_to_txn(db, txn_id, person_id)
                    except Exception:
                        logger.exception("categorization failed for txn %s", txn_id)
                    try:
                        await reconcile_bills(db, person_id)
                    except Exception:
                        logger.exception("bill reconciliation failed for txn %s", txn_id)
            elif status == "merged":
                merged += 1
            elif status == "duplicate":
                duplicate += 1

            await record_event(
                db, channel="sms", status=status, person_id=person_id, sender=sender,
                bank=parsed.bank, last4=parsed.account_last4, amount=parsed.amount,
                direction=parsed.direction, txn_ref=parsed.txn_ref, txn_id=txn_id,
                received_at=received_at,
            )
            await db.commit()

    logger.info(
        "Done: inserted=%d merged=%d duplicate=%d unresolved=%d unparsed=%d",
        inserted, merged, duplicate, unresolved, unparsed,
    )
    await engine.dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="Path to JSON file of {sender, body, received_at} rows")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    asyncio.run(backfill(path=args.path, dry_run=args.dry_run))
