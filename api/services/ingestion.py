"""
Ingestion service — reads parsed transaction batches from the Redis queue
and writes them to Postgres via the transaction repo.

Queue key : finos:parsed_txns
Message   : { holding_id, person_id, source_file, transactions: [...] }
"""

import json
import logging
from redis.exceptions import ConnectionError as RedisConnectionError
from datetime import date
from decimal import Decimal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from api.services.matcher import Candidate, match_or_insert

logger = logging.getLogger(__name__)

QUEUE_KEY = "finos:parsed_txns"


async def process_queue(session: AsyncSession, redis: Redis) -> tuple[int, set[UUID]]:
    """
    Drain the queue. Returns (total_inserted, person_ids_with_new_txns).
    Errors on individual messages are logged and skipped to avoid blocking.

    Statement rows go through the matcher (not a direct insert) so they can
    confirm a provisional SMS/email alert for the same event instead of
    creating a parallel statement row.
    """
    total_inserted = 0
    total_skipped = 0
    person_ids_inserted: set[UUID] = set()

    while True:
        item = await redis.lpop(QUEUE_KEY)
        if item is None:
            break

        try:
            data = json.loads(item)
            holding_id = UUID(data["holding_id"])
            person_id = UUID(data["person_id"])
            source_file = data.get("source_file", "unknown")

            inserted = skipped = 0
            for t in data["transactions"]:
                _, status = await match_or_insert(
                    session,
                    Candidate(
                        account_id=holding_id,
                        person_id=person_id,
                        txn_date=date.fromisoformat(t["txn_date"]),
                        amount=Decimal(str(t["amount"])),
                        description_raw=t["description_raw"],
                        source="statement",
                        merchant_clean=t.get("merchant_clean"),
                        balance=Decimal(str(t["balance"])) if t.get("balance") is not None else None,
                    ),
                )
                if status == "inserted":
                    inserted += 1
                else:
                    skipped += 1
            await session.commit()
            total_inserted += inserted
            total_skipped += skipped
            if inserted:
                person_ids_inserted.add(person_id)
            logger.info(
                "ingestion: %s → inserted=%d skipped=%d (holding=%s)",
                source_file,
                inserted,
                skipped,
                holding_id,
            )

        except Exception:
            await session.rollback()
            logger.exception("Failed to process queue item — dropping and continuing")

    if total_inserted or total_skipped:
        logger.info("ingestion run: total inserted=%d skipped=%d", total_inserted, total_skipped)

    return total_inserted, person_ids_inserted


async def run_ingestion_job() -> None:
    """APScheduler-compatible entry point — creates its own session + Redis handle.
    Silently skips when Redis is not reachable (e.g. local dev without Docker)."""
    from api.core.database import AsyncSessionLocal
    from api.core.redis import get_redis
    from api.services.categorization import run_categorization

    try:
        redis = await get_redis()
        async with AsyncSessionLocal() as session:
            _, person_ids = await process_queue(session, redis)
        if person_ids:
            async with AsyncSessionLocal() as session:
                for pid in person_ids:
                    await run_categorization(session, pid)
    except RedisConnectionError:
        logger.debug("Redis not reachable — skipping ingestion queue poll")
