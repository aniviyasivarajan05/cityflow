import asyncio
import logging
from collections.abc import Awaitable

from app.core.config import Settings
from app.database.postgres import ping_postgres
from app.database.redis import ping_redis
from app.schemas.health import Readiness, ServiceReport, ServiceStatus

logger = logging.getLogger(__name__)


async def check_service(
    name: str, ping: Awaitable[None], timeout: float
) -> ServiceStatus:
    try:
        async with asyncio.timeout(timeout):
            await ping
    except TimeoutError:
        logger.warning("Readiness check for %s timed out", name)
        return ServiceStatus(status="down", detail="Connection timed out")
    except Exception as exc:
        # The cause is logged, not returned, because it can reveal connection details.
        logger.warning("Readiness check for %s failed: %r", name, exc)
        return ServiceStatus(status="down", detail="Connection failed")
    return ServiceStatus(status="up")


async def check_readiness(settings: Settings) -> Readiness:
    timeout = settings.readiness_timeout_seconds
    postgres, redis = await asyncio.gather(
        check_service("postgres", ping_postgres(settings), timeout),
        check_service("redis", ping_redis(settings), timeout),
    )
    ready = postgres.status == "up" and redis.status == "up"
    return Readiness(
        status="ready" if ready else "not_ready",
        services=ServiceReport(postgres=postgres, redis=redis),
    )
