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
