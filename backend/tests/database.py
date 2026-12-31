"""Temporary PostgreSQL databases with the tables of the data pipeline."""

import asyncio
import importlib.util
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from app.core.config import Settings

MIGRATIONS = Path(__file__).resolve().parents[2] / "data_pipeline/migrations/versions"

type Action = Callable[[asyncpg.Connection], Awaitable[object]]


def read_migrations() -> list[str]:
    """Collect the statements of the data pipeline, so the tests use its real tables."""
    statements: list[str] = []
    alembic = SimpleNamespace(op=SimpleNamespace(execute=statements.append))
    original = sys.modules.get("alembic")
    sys.modules["alembic"] = alembic  # type: ignore[assignment]
    try:
        for path in sorted(MIGRATIONS.glob("*.py")):
            spec = importlib.util.spec_from_file_location(path.stem, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.upgrade()
    finally:
        del sys.modules["alembic"]
        if original:
            sys.modules["alembic"] = original
    return statements


@contextmanager
def create_test_database(fill: Action) -> Iterator[Settings]:
    """Yield settings for a new database, which is removed afterwards."""
    settings = Settings()
    name = f"cityflow_test_{uuid4().hex}"
    arguments = {
        "host": settings.postgres_host,
        "port": settings.postgres_port,
        "user": settings.postgres_user,
        "password": settings.postgres_password.get_secret_value(),
        "timeout": 3,
    }

    async def run(database: str, action: Action) -> None:
        connection = await asyncpg.connect(database=database, **arguments)
        try:
            await action(connection)
        finally:
            await connection.close()

    try:
        asyncio.run(
            run(settings.postgres_db, lambda c: c.execute(f"CREATE DATABASE {name}"))
        )
    except (OSError, TimeoutError):
        pytest.skip("PostgreSQL is not running")
    try:
        asyncio.run(run(name, fill))
        yield settings.model_copy(update={"postgres_db": name})
    finally:
        asyncio.run(
            run(
                settings.postgres_db,
                lambda c: c.execute(f"DROP DATABASE {name} WITH (FORCE)"),
            )
        )
