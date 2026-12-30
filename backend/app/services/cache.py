import asyncio
import logging
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ValidationError
from redis.exceptions import RedisError

from app.core.config import Settings
from app.database.redis import open_redis

logger = logging.getLogger(__name__)

# Kept short because an unavailable cache must not hold up the response.
CACHE_TIMEOUT_SECONDS = 0.5
CACHE_ERRORS = (TimeoutError, OSError, RedisError)


async def read_cache(settings: Settings, key: str) -> bytes | None:
    async with asyncio.timeout(CACHE_TIMEOUT_SECONDS), open_redis(settings) as redis:
        return await redis.get(key)


async def write_cache(settings: Settings, key: str, value: str) -> None:
    async with asyncio.timeout(CACHE_TIMEOUT_SECONDS), open_redis(settings) as redis:
        await redis.set(key, value, ex=settings.live_data_cache_seconds)


async def get_or_fetch[T: BaseModel](
    settings: Settings,
    name: str,
    model: type[T],
    fetch: Callable[[], Awaitable[T]],
) -> T:
    """Return the cached value for the configured city, or fetch and cache it."""
    location = f"{settings.city_latitude}:{settings.city_longitude}"
    key = f"cityflow:{name}:{location}:{settings.city_timezone}"
    try:
        cached = await read_cache(settings, key)
    except CACHE_ERRORS as exc:
        logger.warning("Cache read for %s failed: %r", name, exc)
        return await fetch()

    if cached is not None:
        try:
            return model.model_validate_json(cached)
        except ValidationError:
            logger.warning("Ignoring an unreadable cache entry for %s", name)

    value = await fetch()
    try:
        await write_cache(settings, key, value.model_dump_json())
    except CACHE_ERRORS as exc:
        logger.warning("Cache write for %s failed: %r", name, exc)
    return value
