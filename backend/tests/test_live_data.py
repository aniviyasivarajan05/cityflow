from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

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
HOUR = timedelta(hours=1)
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


def elapsed_hours(time: datetime) -> float:
    """A value that rises steadily, so each result reveals the time it belongs to."""
    return (time.replace(tzinfo=UTC) - datetime(2026, 1, 1, tzinfo=UTC)) / HOUR


def build_series(
    params: httpx2.QueryParams, name: str, step: timedelta
) -> dict[str, list[Any]]:
    start = datetime.fromisoformat(params[f"start_{name}"])
    end = datetime.fromisoformat(params[f"end_{name}"])
    times = [start + index * step for index in range((end - start) // step + 1)]
    rising = [elapsed_hours(time) for time in times]
    return {
        "time": [time.strftime("%Y-%m-%dT%H:%M") for time in times],
        "temperature_2m": rising,
        "rain": [0.1] * len(times),
        "pm2_5": rising,
        "pm10": [value + 10 for value in rising],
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
        params = request.url.params
        if "minutely_15" in params:
            series = build_series(params, "minutely_15", timedelta(minutes=15))
            return httpx2.Response(200, json={"minutely_15": series})
        if "hourly" in params:
            series = build_series(params, "hour", HOUR)
            return httpx2.Response(200, json={"hourly": series})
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


def read_hours(body: dict[str, Any], timezone: str) -> list[datetime]:
    times = [datetime.fromisoformat(hour["time"]) for hour in body["hours"]]
    assert len(times) == 24
    assert all(after - before == HOUR for before, after in pairwise(times))
    assert all(time.astimezone(ZoneInfo(timezone)).minute == 0 for time in times)
    assert times[0] <= datetime.now(UTC) < times[0] + 2 * HOUR
    return times


ZONES = ["Asia/Kolkata", "Asia/Kathmandu", "Europe/London"]


@pytest.mark.parametrize("timezone", ZONES)
def test_hourly_weather_matches_local_hours(
    client: TestClient, settings: Settings, timezone: str
) -> None:
    settings.city_timezone = timezone

    body = client.get(HOURLY_WEATHER_URL).json()

    times = read_hours(body, timezone)
    assert body["source"] == SOURCE
    for time, hour in zip(times, body["hours"], strict=True):
        assert hour["temperature_c"] == elapsed_hours(time)
        assert hour["rain_mm"] == 0.4


@pytest.mark.parametrize("timezone", ZONES)
def test_hourly_air_quality_matches_local_hours(
    client: TestClient, settings: Settings, timezone: str
) -> None:
    settings.city_timezone = timezone

    body = client.get(HOURLY_AIR_QUALITY_URL).json()

    times = read_hours(body, timezone)
    assert body["interpolated"] is (timezone != "Europe/London")
    for time, hour in zip(times, body["hours"], strict=True):
        assert hour["pm2_5"] == pytest.approx(elapsed_hours(time), abs=0.06)
        assert hour["pm10"] == pytest.approx(elapsed_hours(time) + 10, abs=0.06)


def change_series(
    change: Callable[[dict[str, list[Any]]], None],
) -> Callable[[httpx2.Request], httpx2.Response]:
    def respond(request: httpx2.Request) -> httpx2.Response:
        body = Provider.succeed(request).json()
        change(next(iter(body.values())))
        return httpx2.Response(200, json=body)

    return respond


def test_gap_in_a_series_is_reported_as_null(
    client: TestClient, provider: Provider
) -> None:
    def remove_values(series: dict[str, list[Any]]) -> None:
        series["rain"][0] = None
        series["pm2_5"][1] = None

    provider.respond = change_series(remove_values)

    weather = client.get(HOURLY_WEATHER_URL).json()["hours"]
    air_quality = client.get(HOURLY_AIR_QUALITY_URL).json()["hours"]

    assert [hour["rain_mm"] for hour in weather[:2]] == [None, 0.4]
    assert [hour["pm2_5"] is None for hour in air_quality[:3]] == [True, True, False]


@pytest.mark.parametrize("name", ["time", "rain"])
def test_incomplete_series_is_rejected(
    client: TestClient, provider: Provider, name: str
) -> None:
    provider.respond = change_series(lambda series: series[name].pop())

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
        lambda _: httpx2.Response(200, json={"current": {}, "hourly": {}, "minutely_15": {}}),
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
