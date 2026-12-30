from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.main import create_app

WEATHER_URL = "/api/v1/weather/current"
AIR_QUALITY_URL = "/api/v1/air-quality/current"
HOURLY_WEATHER_URL = "/api/v1/weather/hourly"
HOURLY_AIR_QUALITY_URL = "/api/v1/air-quality/hourly"
ALL_URLS = [WEATHER_URL, AIR_QUALITY_URL, HOURLY_WEATHER_URL, HOURLY_AIR_QUALITY_URL]
SOURCE = {"name": "Open-Meteo", "url": "https://open-meteo.com/"}

WEATHER_VALUES = {
    "time": "2026-01-05T04:45",
    "interval": 900,
    "temperature_2m": 31.4,
    "rain": 0.2,
    "wind_speed_10m": 12.5,
    "visibility": 17580.0,
}
AIR_QUALITY_VALUES = {
    "time": "2026-01-05T04:00",
    "interval": 3600,
    "pm2_5": 18.3,
    "pm10": 27.9,
    "us_aqi": 64,
}


HOURS = [f"2026-01-05T{hour:02}:00" for hour in range(24)]
HOURLY_WEATHER_VALUES = {
    "time": HOURS,
    "temperature_2m": [25.5, None, *[30.0] * 22],
    "rain": [0.4, *[0.0] * 23],
}
HOURLY_AIR_QUALITY_VALUES = {
    "time": HOURS,
    "pm2_5": [18.3, *[20.0] * 23],
    "pm10": [27.9, *[30.0] * 23],
}


class Provider:
    """Stands in for Open-Meteo and records the requests it receives."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.respond: Callable[[httpx2.Request], httpx2.Response] = self.succeed

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.respond(request)

    @staticmethod
    def succeed(request: httpx2.Request) -> httpx2.Response:
        is_weather = request.url.path == "/v1/forecast"
        if "hourly" in request.url.params:
            hourly = HOURLY_WEATHER_VALUES if is_weather else HOURLY_AIR_QUALITY_VALUES
            return httpx2.Response(200, json={"hourly": hourly})
        values = WEATHER_VALUES if is_weather else AIR_QUALITY_VALUES
        return httpx2.Response(200, json={"current": values})


@pytest.fixture
def provider() -> Provider:
    return Provider()


@pytest.fixture
def client(settings: Settings, provider: Provider) -> Iterator[TestClient]:
    app: FastAPI = create_app(settings)
    with TestClient(app) as client:
        app.state.http_client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(provider)
        )
        yield client


@pytest.fixture(autouse=True)
def cache(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[str, int]]:
    """Replace Redis with a dictionary of values and lifetimes."""
    entries: dict[str, tuple[str, int]] = {}

    async def read(settings: Settings, key: str) -> str | None:
        return entries[key][0] if key in entries else None

    async def write(settings: Settings, key: str, value: str) -> None:
        entries[key] = (value, settings.live_data_cache_seconds)

    monkeypatch.setattr("app.services.cache.read_cache", read)
    monkeypatch.setattr("app.services.cache.write_cache", write)
    return entries


def test_weather_returns_provider_values(
    client: TestClient, provider: Provider
) -> None:
    response = client.get(WEATHER_URL)

    assert response.status_code == 200
    assert response.json() == {
        "updated_at": "2026-01-05T04:45:00Z",
        "source": SOURCE,
        "temperature_c": 31.4,
        "rain_mm": 0.2,
        "rain_interval_minutes": 15,
        "wind_speed_kmh": 12.5,
        "visibility_m": 17580.0,
    }
    request = provider.requests[0]
    assert request.url.host == "api.open-meteo.com"
    assert request.url.params["latitude"] == "9.9312"
    assert request.url.params["longitude"] == "76.2673"


def test_air_quality_returns_provider_values(
    client: TestClient, provider: Provider
) -> None:
    response = client.get(AIR_QUALITY_URL)

    assert response.status_code == 200
    assert response.json() == {
        "updated_at": "2026-01-05T04:00:00Z",
        "source": SOURCE,
        "pm2_5": 18.3,
        "pm10": 27.9,
        "us_aqi": 64,
    }
    assert provider.requests[0].url.host == "air-quality-api.open-meteo.com"


def test_hourly_weather_returns_24_hours(
    client: TestClient, provider: Provider
) -> None:
    body = client.get(HOURLY_WEATHER_URL).json()

    assert body["source"] == SOURCE
    assert len(body["hours"]) == 24
    assert body["hours"][:2] == [
        {"time": "2026-01-05T00:00:00Z", "temperature_c": 25.5, "rain_mm": 0.4},
        {"time": "2026-01-05T01:00:00Z", "temperature_c": None, "rain_mm": 0.0},
    ]
    assert provider.requests[0].url.params["forecast_hours"] == "24"


def test_hourly_air_quality_returns_24_hours(client: TestClient) -> None:
    body = client.get(HOURLY_AIR_QUALITY_URL).json()

    assert body["source"] == SOURCE
    assert len(body["hours"]) == 24
    assert body["hours"][0] == {
        "time": "2026-01-05T00:00:00Z",
        "pm2_5": 18.3,
        "pm10": 27.9,
    }


def test_hourly_series_of_unequal_length_are_rejected(
    client: TestClient, provider: Provider
) -> None:
    provider.respond = lambda _: httpx2.Response(
        200, json={"hourly": HOURLY_WEATHER_VALUES | {"rain": [0.0]}}
    )

    assert client.get(HOURLY_WEATHER_URL).status_code == 503


def test_missing_measurement_is_reported_as_null(
    client: TestClient, provider: Provider
) -> None:
    provider.respond = lambda _: httpx2.Response(
        200, json={"current": WEATHER_VALUES | {"visibility": None}}
    )

    assert client.get(WEATHER_URL).json()["visibility_m"] is None


def time_out(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ReadTimeout("provider detail", request=request)


@pytest.mark.parametrize("url", ALL_URLS)
@pytest.mark.parametrize(
    "respond",
    [
        time_out,
        lambda _: httpx2.Response(500),
        lambda _: httpx2.Response(200, text="not json"),
        lambda _: httpx2.Response(200, json={"current": {}, "hourly": {}}),
    ],
    ids=["timeout", "server-error", "invalid-json", "missing-values"],
)
def test_provider_failure_returns_503_and_is_not_cached(
    client: TestClient,
    provider: Provider,
    cache: dict[str, tuple[str, int]],
    respond: Callable[[httpx2.Request], httpx2.Response],
    url: str,
) -> None:
    provider.respond = respond

    response = client.get(url)

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "service_unavailable",
            "message": "The data provider is temporarily unavailable",
            "details": None,
        }
    }
    assert cache == {}


@pytest.mark.parametrize("url", ALL_URLS)
def test_second_request_is_served_from_the_cache(
    client: TestClient,
    provider: Provider,
    cache: dict[str, tuple[str, int]],
    url: str,
) -> None:
    first = client.get(url)
    second = client.get(url)

    assert first.json() == second.json()
    assert len(provider.requests) == 1
    assert [lifetime for _, lifetime in cache.values()] == [900]


def test_unreadable_cache_entry_is_replaced(
    client: TestClient, provider: Provider, cache: dict[str, tuple[str, int]]
) -> None:
    client.get(WEATHER_URL)
    key = next(iter(cache))
    cache[key] = ("{}", 900)

    assert client.get(WEATHER_URL).status_code == 200
    assert len(provider.requests) == 2
    assert cache[key][0] != "{}"


@pytest.mark.parametrize("error", [RedisConnectionError(), TimeoutError()])
@pytest.mark.parametrize("operation", ["read_cache", "write_cache"])
def test_redis_failure_does_not_affect_the_response(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    error: Any,
) -> None:
    monkeypatch.setattr(
        f"app.services.cache.{operation}", AsyncMock(side_effect=error)
    )

    assert client.get(WEATHER_URL).status_code == 200
