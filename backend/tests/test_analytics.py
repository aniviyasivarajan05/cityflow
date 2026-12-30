import asyncio
import importlib.util
import json
import sys
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4
from zoneinfo import ZoneInfo

import asyncpg
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.main import create_app

BASE = "/api/v1/analytics"
PATHS = ["/summary", "/hourly-profile", "/heatmap", "/sensors", "/sensors/101"]
MIGRATIONS = Path(__file__).resolve().parents[2] / "data_pipeline/migrations/versions"
ZONE = ZoneInfo("America/Los_Angeles")
FRIDAY = date(2017, 3, 10)
DAYS = 4  # Friday to Monday, with the change to daylight saving time on Sunday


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


def get_speed(sensor: str, day: date, hour: int) -> tuple[float, int]:
    """Return speed and congested readings. Weekdays are slow at 08:00."""
    if hour == 8 and day.isoweekday() <= 5:
        return (30.0, 12) if sensor == "101" else (60.0, 6)
    return 100.0, 0


async def fill(connection: asyncpg.Connection) -> None:
    for statement in read_migrations():
        await connection.execute(statement)
    first = datetime(2017, 3, 10, tzinfo=ZONE)
    last = datetime(2017, 3, 13, 23, 55, tzinfo=ZONE)
    source = await connection.fetchval(
        "INSERT INTO traffic.data_sources (slug, title, label, region, url, doi, "
        "licence, licence_url, files, time_zone, first_reading_at, last_reading_at) "
        "VALUES ('pems-bay', 'PEMS-BAY', 'historical', 'Test region', 'url', 'doi', "
        "'CC BY 4.0', 'licence', '[]', 'America/Los_Angeles', $1, $2) RETURNING id",
        first,
        last,
    )
    results = {
        "method": {"congestion_ratio": 0.7, "free_flow_percentile": 85.0},
        "ratios": {},
        "trend": None,
        "seasonality": None,
        "weekday_weekend": None,
        "autocorrelation": [{"lag_hours": 1, "network": 0.5, "median_sensor": None}],
    }
    await connection.executemany(
        "INSERT INTO traffic.analysis_results VALUES ($1, $2, $3)",
        [(source, name, json.dumps(value)) for name, value in results.items()],
    )
    ids = {}
    for sensor, free_flow in (("101", 100.0), ("102", 100.0), ("103", None)):
        ids[sensor] = await connection.fetchval(
            "INSERT INTO traffic.sensors (data_source_id, external_id, freeway, "
            "direction, lane_type, lanes, location, free_flow_kmh) VALUES ($1, $2, 101, "
            "'N', 'ML', 3, ST_SetSRID(ST_MakePoint(-121.9, 37.3), 4326), $3) "
            "RETURNING id",
            source,
            sensor,
            free_flow,
        )

    hourly, daily, network = [], [], []
    hours = int((last - first) / timedelta(hours=1)) + 1
    for index in range(hours):
        start = first.astimezone(ZoneInfo("UTC")) + timedelta(hours=index)
        local = start.astimezone(ZONE)
        day, hour = local.date(), local.hour
        total = [0, 0, 0.0]
        for sensor in ("101", "102"):
            speed, congested = get_speed(sensor, day, hour)
            # Sensor 102 has no usable readings from Saturday on.
            analysed = 12 if sensor == "101" or day == FRIDAY else 0
            congested = min(congested, analysed)
            mean = speed if analysed else None
            hourly.append((ids[sensor], start, mean, mean, analysed, congested))
            daily.append((ids[sensor], day, 12, analysed, congested, speed * analysed))
            total = [
                total[0] + analysed,
                total[1] + congested,
                total[2] + speed * analysed,
            ]
        network.append((source, start, day, hour, day.isoweekday(), 36, *total))
        daily.append((ids["103"], day, 12, 0, 0, 0.0))
    await connection.executemany(
        "INSERT INTO traffic.hourly_speeds (sensor_id, hour_start, mean_speed_mph, "
        "mean_speed_kmh, observed_readings, filled_readings, missing_readings, "
        "duplicated_readings, analysed_readings, congested_readings) "
        "VALUES ($1, $2, $3, $4, 12, 0, 0, 0, $5, $6)",
        hourly,
    )
    await connection.executemany(
        "INSERT INTO traffic.daily_sensor_speeds AS d VALUES ($1, $2, $3, $4, $5, $6) "
        "ON CONFLICT (sensor_id, local_date) DO UPDATE SET "
        "total_readings = d.total_readings + excluded.total_readings, "
        "analysed_readings = d.analysed_readings + excluded.analysed_readings, "
        "congested_readings = d.congested_readings + excluded.congested_readings, "
        "speed_sum_kmh = d.speed_sum_kmh + excluded.speed_sum_kmh",
        daily,
    )
    await connection.executemany(
        "INSERT INTO traffic.network_hours VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
        network,
    )
    await connection.executemany(
        "INSERT INTO traffic.daily_speed_bins VALUES ($1, $2, $3, $4)",
        [(source, FRIDAY, 30, 12), (source, FRIDAY, 40, 36)],
    )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    """A temporary database with known values, separate from the real one."""
    settings = Settings()
    name = f"cityflow_test_{uuid4().hex}"
    arguments = {
        "host": settings.postgres_host,
        "port": settings.postgres_port,
        "user": settings.postgres_user,
        "password": settings.postgres_password.get_secret_value(),
        "timeout": 3,
    }

    async def run(database: str, action: Any) -> None:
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


@pytest.fixture(autouse=True)
def cache(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[str, int]]:
    entries: dict[str, tuple[str, int]] = {}

    async def read(settings: Settings, key: str) -> str | None:
        return entries[key][0] if key in entries else None

    async def write(settings: Settings, key: str, value: str, seconds: int) -> None:
        entries[key] = (value, seconds)

    monkeypatch.setattr("app.services.cache.read_cache", read)
    monkeypatch.setattr("app.services.cache.write_cache", write)
    return entries


@pytest.fixture
def api(database: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as client:
        yield client


def get(api: TestClient, path: str, **params: Any) -> Any:
    response = api.get(f"{BASE}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_summary_weighs_every_reading_equally(api: TestClient) -> None:
    summary = get(api, "/summary")

    # 95 hours of sensor 101 and 24 hours of sensor 102, with 12 readings each
    analysed = (95 + 24) * 12
    speed_sum = 12 * (100 * (95 + 24) - 70 - 70 - 40)
    assert summary["analysed_readings"] == analysed
    assert summary["average_speed_kmh"] == round(speed_sum / analysed, 2)
    assert summary["congestion_rate"] == round((12 + 12 + 6) / analysed, 4)
    assert summary["coverage"] == round(analysed / (95 * 36), 4)
    assert (summary["days"], summary["sensors"]) == (DAYS, 2)
    # At 08:00: 30 of 60 readings, at 30 km/h twice, 60 once and 100 twice
    assert summary["worst_hour"] == {
        "hour": 8,
        "congestion_rate": 0.5,
        "average_speed_kmh": 64.0,
    }
    assert summary["dataset"]["label"] == "historical"
    assert summary["dataset"]["first_date"] == "2017-03-10"
    assert summary["dataset"]["last_date"] == "2017-03-13"
    assert summary["full_period"]["autocorrelation"][0]["network"] == 0.5


def test_speed_distribution_includes_empty_bins(api: TestClient) -> None:
    bins = get(api, "/summary")["speed_distribution"]

    assert bins == [
        {"from_kmh": 30, "to_kmh": 35, "share": 0.25},
        {"from_kmh": 35, "to_kmh": 40, "share": 0.0},
        {"from_kmh": 40, "to_kmh": 45, "share": 0.75},
    ]


def test_filters_select_dates_and_weekdays(api: TestClient) -> None:
    friday = get(api, "/summary", start_date="2017-03-10", end_date="2017-03-10")
    assert (friday["days"], friday["analysed_readings"]) == (1, 2 * 24 * 12)

    weekend = get(api, "/summary", day_type="weekend")
    # Sunday has 23 hours.
    assert (weekend["days"], weekend["analysed_readings"]) == (2, 47 * 12)
    assert weekend["congestion_rate"] == 0
    assert weekend["worst_hour"] is None
    assert weekend["selection"]["day_type"] == "weekend"


def test_hourly_profile_separates_weekdays_and_weekends(api: TestClient) -> None:
    weekday, weekend = get(api, "/hourly-profile")["series"]

    assert (weekday["day_type"], weekend["day_type"]) == ("weekday", "weekend")
    assert [entry["hour"] for entry in weekday["hours"]] == list(range(24))
    # Two hours at 30 km/h and one at 60 km/h
    assert weekday["hours"][8]["average_speed_kmh"] == 40
    assert weekday["hours"][8]["congestion_rate"] == round(30 / 36, 4)
    assert weekend["hours"][8]["average_speed_kmh"] == 100

    only = get(api, "/hourly-profile", day_type="weekend")["series"]
    assert [series["day_type"] for series in only] == ["weekend"]


def test_heatmap_has_a_cell_for_every_hour(api: TestClient) -> None:
    cells = get(api, "/heatmap")["cells"]

    assert len(cells) == 7 * 24
    by_time = {(cell["iso_weekday"], cell["hour"]): cell for cell in cells}
    assert by_time[5, 8]["average_speed_kmh"] == 45
    assert by_time[1, 8]["average_speed_kmh"] == 30
    # The hour skipped on Sunday, and a weekday outside the data
    assert by_time[7, 2]["average_speed_kmh"] is None
    assert by_time[3, 8]["congestion_rate"] is None


def test_sensors_are_ordered_by_congestion_with_enough_coverage(
    api: TestClient,
) -> None:
    everything = get(api, "/sensors", min_coverage=0)
    assert [s["sensor_id"] for s in everything["sensors"]] == ["101", "102", "103"]
    first, second, empty = everything["sensors"]
    assert first["congestion_rate"] == round(24 / (95 * 12), 4)
    assert first["speed_ratio"] == round(round((9500 - 140) / 95, 2) / 100, 4)
    assert first["coverage"] == 1
    assert second["coverage"] == round(24 / 95, 4)
    assert (empty["average_speed_kmh"], empty["speed_ratio"]) == (None, None)

    covered = get(api, "/sensors")
    assert [s["sensor_id"] for s in covered["sensors"]] == ["101"]
    limited = get(api, "/sensors", min_coverage=0, limit=1)
    assert (limited["total"], len(limited["sensors"])) == (3, 1)


def test_sensor_detail_uses_local_hours(api: TestClient) -> None:
    detail = get(api, "/sensors/101")

    weekday, weekend = detail["series"]
    slow = [
        entry["hour"] for entry in weekday["hours"] if entry["average_speed_kmh"] < 100
    ]
    assert slow == [8]
    assert weekday["hours"][8] == {
        "hour": 8,
        "average_speed_kmh": 30.0,
        "congestion_rate": 1.0,
    }
    assert weekend["hours"][2]["average_speed_kmh"] == 100
    assert (detail["lanes"], detail["sensor"]["sensor_id"]) == (3, "101")


def test_sensor_without_data_has_empty_hours(api: TestClient) -> None:
    detail = get(api, "/sensors/103")

    hours = detail["series"][0]["hours"]
    assert {entry["average_speed_kmh"] for entry in hours} == {None}


def test_unknown_sensor_is_not_found(api: TestClient) -> None:
    response = api.get(f"{BASE}/sensors/999")

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "There is no sensor 999"


@pytest.mark.parametrize("path", PATHS)
def test_dates_without_data_are_rejected(api: TestClient, path: str) -> None:
    response = api.get(f"{BASE}{path}", params={"start_date": "2020-01-01"})

    assert response.status_code == 422
    message = response.json()["error"]["message"]
    assert message == "The data covers 2017-03-10 to 2017-03-13"


def test_repeated_request_is_served_from_the_cache(
    api: TestClient, cache: dict[str, tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = get(api, "/heatmap", day_type="weekday")
    monkeypatch.setattr(
        "app.services.analytics.read_heatmap", AsyncMock(side_effect=AssertionError)
    )

    assert get(api, "/heatmap", day_type="weekday") == first
    ((key, (_, seconds)),) = cache.items()
    assert key == "cityflow:analytics:1:heatmap:None:None:weekday"
    assert seconds == Settings().analytics_cache_seconds


@pytest.mark.parametrize("path", PATHS)
def test_analytics_work_without_redis(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    for operation in ("read_cache", "write_cache"):
        monkeypatch.setattr(
            f"app.services.cache.{operation}",
            AsyncMock(side_effect=RedisConnectionError()),
        )

    get(api, path)


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/summary", {"start_date": "2017-13-01"}),
        ("/summary", {"day_type": "holiday"}),
        ("/heatmap", {"start_date": "2017-03-12", "end_date": "2017-03-11"}),
        ("/sensors", {"limit": 501}),
        ("/sensors", {"min_coverage": 1.5}),
        ("/sensors/1'--", {}),
    ],
)
def test_invalid_parameters_are_rejected(
    client: TestClient, path: str, params: dict[str, Any]
) -> None:
    response = client.get(f"{BASE}{path}", params=params)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unprocessable_entity"


@pytest.mark.parametrize("path", PATHS)
def test_unavailable_database_is_reported(settings: Settings, path: str) -> None:
    offline = settings.model_copy(
        update={"postgres_port": 1, "analytics_timeout_seconds": 0.5}
    )
    with TestClient(create_app(offline)) as client:
        response = client.get(f"{BASE}{path}")

    assert response.status_code == 503
    message = response.json()["error"]["message"]
    assert message == "Traffic analytics are temporarily unavailable"
