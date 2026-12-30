from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.core.config import Settings


def open_redis(settings: Settings) -> Redis:
    # Retries are disabled so an outage is reported at once.
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        retry=Retry(NoBackoff(), 0),
    )


async def ping_redis(settings: Settings) -> None:
    async with open_redis(settings) as client:
        await client.ping()
