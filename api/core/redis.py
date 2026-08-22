from redis.asyncio import Redis
from redis.asyncio import from_url as redis_from_url

from api.core.config import settings

_client: Redis | None = None


async def get_redis() -> Redis:
    global _client
    if _client is None:
        _client = redis_from_url(settings.redis_url)
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
