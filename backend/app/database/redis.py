from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.core.config import Settings


async def ping_redis(settings: Settings) -> None:
    # Retries are disabled so an outage is reported at once.
    async with Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        retry=Retry(NoBackoff(), 0),
    ) as client:
        await client.ping()
