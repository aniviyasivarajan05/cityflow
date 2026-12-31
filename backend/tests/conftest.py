from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def settings() -> Settings:
    # Explicit values keep the tests independent of the local .env file.
    return Settings(
        _env_file=None,
        app_name="CityFlow Test",
        app_env="staging",
        cors_origins=["http://frontend.test"],
        city_name="Kochi",
        city_state="Kerala",
        city_country="India",
        city_latitude=9.9312,
        city_longitude=76.2673,
        city_timezone="Asia/Kolkata",
        readiness_timeout_seconds=0.05,
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def memory_cache(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[str, int]]:
    """Replace Redis and return its entries as value and lifetime by key."""
    entries: dict[str, tuple[str, int]] = {}

    async def read(settings: Settings, key: str) -> str | None:
        return entries[key][0] if key in entries else None

    async def write(settings: Settings, key: str, value: str, seconds: int) -> None:
        entries[key] = (value, seconds)

    monkeypatch.setattr("app.services.cache.read_cache", read)
    monkeypatch.setattr("app.services.cache.write_cache", write)
    return entries
