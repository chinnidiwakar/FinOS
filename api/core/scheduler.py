import contextlib
import logging
import secrets

from apscheduler.schedulers.asyncio import AsyncIOScheduler

logger = logging.getLogger(__name__)

_scheduler = AsyncIOScheduler()

# Atomically release the lock only if we still own it (avoids deleting a lock a
# different worker acquired after ours expired).
_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
else
  return 0
end
"""


def get_scheduler() -> AsyncIOScheduler:
    return _scheduler


def start_scheduler() -> None:
    _scheduler.start()
    logger.info("Scheduler started")


def shutdown_scheduler() -> None:
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


@contextlib.asynccontextmanager
async def job_lock(name: str, ttl: int):
    """
    Distributed lock so a scheduled job body runs on only ONE worker per tick.

    The API serves with `uvicorn --workers N`; each worker runs its own
    in-memory scheduler, so without this every interval job would fire N times
    concurrently. Yields True if the lock was acquired (run the job), else False
    (another worker has it — skip). Fails open if Redis is unreachable.
    """
    key = f"finos:joblock:{name}"
    token = secrets.token_urlsafe(12)
    acquired = False
    try:
        from api.core.redis import get_redis

        redis = await get_redis()
        acquired = bool(await redis.set(key, token, nx=True, ex=ttl))
    except Exception:
        logger.warning("job_lock(%s): Redis unavailable — running unlocked", name)
        yield True
        return

    try:
        yield acquired
    finally:
        if acquired:
            try:
                redis = await get_redis()
                await redis.eval(_RELEASE_LUA, 1, key, token)
            except Exception:
                pass  # lock will expire on its own via TTL


def locked(name: str, fn, ttl: int):
    """Wrap a scheduled coroutine so only one worker executes it per tick."""

    async def _wrapper() -> None:
        async with job_lock(name, ttl) as acquired:
            if acquired:
                await fn()

    _wrapper.__name__ = f"locked_{name}"
    return _wrapper
