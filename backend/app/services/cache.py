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


async def write_cache(settings: Settings, key: str, value: str, seconds: int) -> None:
    async with asyncio.timeout(CACHE_TIMEOUT_SECONDS), open_redis(settings) as redis:
        await redis.set(key, value, ex=seconds)


async def get_or_fetch[T: BaseModel](
    settings: Settings,
    name: str,
    model: type[T],
    fetch: Callable[[], Awaitable[T]],
) -> T:
    """Return the cached value for the configured city, or fetch and cache it."""
    location = f"{settings.city_latitude}:{settings.city_longitude}"
    key = f"cityflow:{name}:{location}:{settings.city_timezone}"
    seconds = settings.live_data_cache_seconds
    return await get_or_load(settings, key, seconds, model, fetch)


async def get_or_load[T: BaseModel](
    settings: Settings,
    key: str,
    seconds: int,
    model: type[T],
    load: Callable[[], Awaitable[T]],
) -> T:
    """Return the cached value, or load and cache it. Works without a cache too."""
    try:
        cached = await read_cache(settings, key)
    except CACHE_ERRORS as exc:
        logger.warning("Cache read for %s failed: %r", key, exc)
        return await load()

    if cached is not None:
        try:
            return model.model_validate_json(cached)
        except ValidationError:
            logger.warning("Ignoring an unreadable cache entry for %s", key)

    value = await load()
    try:
        await write_cache(settings, key, value.model_dump_json(), seconds)
    except CACHE_ERRORS as exc:
        logger.warning("Cache write for %s failed: %r", key, exc)
    return value
