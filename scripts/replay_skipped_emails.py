"""
Replay historical skipped/unresolved email ingest rows.

Because the poller filters -label:finos/processed and that label is set even for
skipped messages, these emails will never be retried automatically. This script:

  1. Selects email_messages rows with status in {skipped, unresolved_account, error}
  2. Re-fetches raw bytes from Gmail by gmail_msg_id (using the person's connection)
  3. Re-runs parse_email_raw → match_or_insert (idempotent via Tier-0/Tier-1 dedup)
  4. Updates email_messages status + writes a new ingest_events row

Usage:
    python scripts/replay_skipped_emails.py [--dry-run] [--limit N] [--person-id UUID]

--dry-run   : parse and print results; do not write to DB
--limit N   : process at most N messages (default: 200, useful for first run)
--person-id : restrict to one person (default: all)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env before importing api modules
env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip())

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def replay(*, dry_run: bool, limit: int, person_id_filter: str | None) -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from sqlalchemy.orm import sessionmaker

    from pathlib import Path as _Path

    from api.core.config import settings
    from api.repos.connections import list_active_by_provider
    from api.services.email_ingest import (
        build_client_for_connection,
        _extract_attachments,
        reconcile_message,
    )
    from parsers.email_parser import parse_email_raw

    engine = create_async_engine(settings.database_url, echo=False)
    SessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)  # type: ignore[call-overload]

    async with SessionLocal() as db:
        # Fetch all google connections (per-profile OAuth)
        connections = await list_active_by_provider(db, "google")
        if not connections:
            logger.error("No active Google connections found — run seed_gmail_connection.py first.")
            return

        for conn in connections:
            pid = str(conn.person_id)
            if person_id_filter and pid != person_id_filter:
                continue

            logger.info("Processing person %s …", pid)

            res = await db.execute(
                text("""
                    SELECT gmail_msg_id, status, received_at
                    FROM email_messages
                    WHERE person_id = :pid
                      AND status IN ('skipped', 'unresolved_account', 'error')
                    ORDER BY received_at DESC
                    LIMIT :lim
                """),
                {"pid": pid, "lim": limit},
            )
            rows = res.mappings().all()
            logger.info("  Found %d messages to replay", len(rows))
            if not rows:
                continue

            gmail_client = build_client_for_connection(conn)

            ok = skipped = errors = 0
            for row in rows:
                msg_id = row["gmail_msg_id"]
                received_at = row["received_at"] or datetime.utcnow()
                logger.debug("  Replaying %s (was: %s)", msg_id, row["status"])

                if dry_run:
                    try:
                        raw = await gmail_client.get_raw(msg_id)
                    except Exception as e:
                        logger.warning("  Could not fetch %s: %s", msg_id, e)
                        errors += 1
                        continue
                    if raw is None:
                        errors += 1
                        continue

                    import email as _email_mod
                    import email.policy as _email_policy
                    try:
                        msg_obj = _email_mod.message_from_bytes(raw, policy=_email_policy.default)
                        sender  = str(msg_obj.get("From", ""))
                        subject = str(msg_obj.get("Subject", ""))
                    except Exception:
                        sender = subject = ""

                    attachments = _extract_attachments(raw)
                    pdf_attachments = [(fn, ct) for fn, ct in attachments if _Path(fn.lower()).suffix == ".pdf"]
                    if pdf_attachments:
                        logger.info(
                            "  [DRY-RUN] %s → statement attachment(s): %s",
                            msg_id, [fn for fn, _ in pdf_attachments],
                        )
                        ok += 1
                        continue

                    parsed = parse_email_raw(raw, sender, subject, received_at)
                    if parsed is None:
                        logger.debug("  %s still skipped after re-parse", msg_id)
                        skipped += 1
                        continue
                    logger.info(
                        "  [DRY-RUN] %s → %s %s last4=%s bank=%s ref=%s",
                        msg_id, parsed.direction, parsed.amount,
                        parsed.account_last4, parsed.bank, parsed.txn_ref,
                    )
                    ok += 1
                    continue

                try:
                    status = await reconcile_message(db, gmail_client, msg_id, conn.person_id, received_at)
                except Exception as e:
                    logger.warning("  Error on %s: %s", msg_id, e)
                    errors += 1
                    continue

                if status in ("inserted", "merged", "duplicate"):
                    ok += 1
                    logger.info("  %s → %s", msg_id, status)
                elif status == "skipped":
                    skipped += 1
                else:
                    errors += 1

            logger.info(
                "  Person %s: %d recovered, %d still-skipped, %d errors",
                pid, ok, skipped, errors,
            )

    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay skipped email ingest rows.")
    parser.add_argument("--dry-run", action="store_true", help="Parse only, no DB writes")
    parser.add_argument("--limit", type=int, default=200, help="Max messages per person (default 200)")
    parser.add_argument("--person-id", help="Restrict to one person UUID")
    args = parser.parse_args()

    asyncio.run(replay(dry_run=args.dry_run, limit=args.limit, person_id_filter=args.person_id))


if __name__ == "__main__":
    main()
