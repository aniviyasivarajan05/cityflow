import asyncpg

from app.core.config import Settings


def create_pool(settings: Settings) -> asyncpg.Pool:
    """Return a pool that connects on first use, so the API can start without it."""
    return asyncpg.create_pool(
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        min_size=0,
        max_size=5,
        timeout=settings.analytics_timeout_seconds,
        command_timeout=settings.analytics_timeout_seconds,
    )


async def ping_postgres(settings: Settings) -> None:
    connection = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
    )
    try:
        await connection.execute("SELECT 1")
    finally:
        # terminate() closes immediately; close() could wait on an unresponsive server.
        connection.terminate()
