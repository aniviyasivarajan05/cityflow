import asyncpg

from app.core.config import Settings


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
