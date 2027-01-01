import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.main import create_app
from database import create_test_database, read_migrations

BASE = "/api/v1/forecasts"
ISSUED = datetime(2017, 6, 14, 0, 0, tzinfo=UTC)
TIMES = [ISSUED, ISSUED + timedelta(minutes=30)]
AT = {"issued_at": "2017-06-14T00:00:00Z"}
HORIZONS = [15, 30, 60, 120]
REQUESTS = [
    ("/model", {}),
    ("/times", {}),
    ("/network", AT),
    ("/sensors/101", AT),
    ("/accuracy", {}),
    ("/levels", {}),
    ("/comparison", {}),
]

METRICS = {"windows": 10, "mae": 2.1234, "rmse": 4.5, "mape": 3.456}
SEGMENTS = ("all", "congested", "weekday_peak")
COMPARISON = {"improvement": 19.04, "interval": [17.96, 20.31]}
INTERVAL = {"windows": 10, "coverage": 0.79848, "mean_width": 8.123}
DETAILS = {
    "model_type": "XGBoost",
    "scope": "Bay Area only",
    "training_period": ["2017-01-01T08:00:00+00:00", "2017-05-08T03:55:00+00:00"],
    "test_period": ["2017-05-26T02:35:00+00:00", "2017-07-01T06:55:00+00:00"],
    "sensors": 2,
    "features": 49,
    "horizons_minutes": HORIZONS,
    "interval_level": 0.8,
    "congestion_ratio": 0.7,
    "factors": {
        name: [{"feature": "speed", "label": "Latest speed", "importance_kmh": 1.5}]
        for name in ("all", "congested")
    },
    "models": [
        {
            "name": "xgboost",
            "label": "XGBoost",
            "role": "selected",
            "metrics": {
                str(minutes): dict.fromkeys(SEGMENTS, METRICS) for minutes in HORIZONS
            },
        }
    ],
    "comparison": {
        str(minutes): {"baseline": "last_value", **dict.fromkeys(SEGMENTS, COMPARISON)}
        for minutes in HORIZONS
    },
    "intervals": {
        str(minutes): dict.fromkeys(SEGMENTS, INTERVAL) for minutes in HORIZONS
    },
    "sensor_errors": {
        str(minutes): {"50": 2.0, "100": 9.5, "worst_sensor": "102"}
        for minutes in HORIZONS
    },
}

LEVEL_KEYS = ("severe", "congested", "slow", "free")
SCORES = {
    "matrix": [[2, 1, 0, 0], [0, 1, 0, 0], [0, 0, 3, 1], [0, 0, 0, 9]],
    "recall": dict(zip(LEVEL_KEYS, (0.666667, 1, 0.75, 1), strict=True)),
    "precision": dict(zip(LEVEL_KEYS, (1, 0.5, 1, None), strict=True)),
    "accuracy": 0.882353,
    "average_recall": 0.854167,
    "congestion_recall": 1.0,
    "congestion_precision": 1.0,
}
LEVEL_RESULTS = {
    "levels": [
        {"key": key, "label": key.title(), "from_ratio": ratio}
        for key, ratio in zip(LEVEL_KEYS, (0, 0.5, 0.7, 0.85), strict=True)
    ],
    "horizons": {
        str(minutes): {
            "windows": 17,
            "observed": {},
            "model": SCORES,
            "baseline": {"name": "last_value", "label": "Last value", **SCORES},
            "average_recall_difference": [0.01, 0.03],
        }
        for minutes in HORIZONS
    },
}


FIGURES = {"windows": 10, "mae": 2.5, "rmse": 4.5, "mape": 3.0}
NETWORK_FIGURES = FIGURES | {"mae_spread": 0.02, "rmse_spread": 0.03, "coverage": 0.79}
DIFFERENCE = {
    "improvement": -4.5,
    "interval": [-6.0, -3.0],
    "verdict": "worse",
    "days": 36,
    "days_better": 2,
}


def create_compared_model(name: str, label: str, family: str) -> dict[str, Any]:
    network = family == "neural_network"
    figures = NETWORK_FIGURES if network else FIGURES
    shares = dict(zip(LEVEL_KEYS, (0.6, 0.5, None, 0.98), strict=True))
    return {
        "name": name,
        "label": label,
        "family": family,
        "training_runs": 3 if network else 1,
        "validation_mae": 2.9,
        "validation_mae_spread": 0.01 if network else None,
        "horizons": {
            str(minutes): {
                "all": figures,
                "congested": figures,
                "weekday_peak": figures,
                "levels": shares | {"average": 0.69},
            }
            for minutes in HORIZONS
        },
        "size": {
            "bytes": 120_000,
            "parameters": 25_000,
            "training_seconds": 1_230.0,
            "forecast_milliseconds": 12.3,
        }
        if network
        else None,
    }


COMPARISON_RESULTS = {
    "data_version": "abc",
    "run_id": "run1",
    "reference": "xgboost",
    "chosen": "xgboost",
    "windows": {"validation": 20, "test": 10},
    "models": [
        create_compared_model("xgboost", "XGBoost", "machine_learning"),
        create_compared_model("gru", "GRU", "neural_network"),
    ],
    "comparison": {
        "gru": {
            period: {
                "all": dict.fromkeys(("average", *map(str, HORIZONS)), DIFFERENCE)
            }
            for period in ("validation", "test")
        }
    },
}


async def create_tables(connection: asyncpg.Connection) -> None:
    for statement in read_migrations():
        await connection.execute(statement)


async def fill(connection: asyncpg.Connection) -> None:
    """Sensor 101 is slow. Sensor 102 has a gap. Sensor 103 has no forecasts."""
    await create_tables(connection)
    source = await connection.fetchval(
        "INSERT INTO traffic.data_sources (slug, title, label, region, url, doi, "
        "licence, licence_url, files, time_zone, first_reading_at, last_reading_at) "
        "VALUES ('pems-bay', 'PEMS-BAY', 'historical', 'San Francisco Bay Area', "
        "'url', 'doi', 'CC BY 4.0', 'licence', '[]', 'America/Los_Angeles', $1, $1) "
        "RETURNING id",
        ISSUED,
    )
    run = await connection.fetchval(
        "INSERT INTO traffic.forecast_runs (data_source_id, model_name, model_version, "
        "data_version, issue_interval_minutes, default_issued_at, details) "
        "VALUES ($1, 'speed-forecast', '1.0.0', 'abc', 30, $2, $3) RETURNING id",
        source,
        ISSUED,
        json.dumps(DETAILS),
    )
    await connection.execute(
        "INSERT INTO traffic.forecast_level_results (run_id, results) VALUES ($1, $2)",
        run,
        json.dumps(LEVEL_RESULTS),
    )
    await connection.execute(
        "INSERT INTO traffic.forecast_model_comparisons (run_id, version, results) "
        "VALUES ($1, 'run1', $2)",
        run,
        json.dumps(COMPARISON_RESULTS),
    )
    ids = [
        await connection.fetchval(
            "INSERT INTO traffic.sensors (data_source_id, external_id, freeway, "
            "direction, lane_type, lanes, location) VALUES ($1, $2, 85, 'S', 'ML', 3, "
            "ST_SetSRID(ST_MakePoint(-121.9, 37.3), 4326)) RETURNING id",
            source,
            sensor,
        )
        for sensor in ("101", "102", "103")
    ]
    await connection.executemany(
        "INSERT INTO traffic.forecast_sensors VALUES ($1, $2, 100)",
        [(run, sensor) for sensor in ids[:2]],
    )
    await connection.executemany(
        "INSERT INTO traffic.speed_forecasts (issued_at, target_at, run_id, sensor_id, "
        "speed_kmh, lower_kmh, upper_kmh, observed_kmh, horizon_minutes, evaluated) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
        [
            (
                time,
                time + timedelta(minutes=minutes),
                run,
                sensor,
                speed,
                speed - 10,
                speed + 10,
                observed,
                minutes,
                observed is not None,
            )
            for time in TIMES
            for minutes in HORIZONS
            for sensor, speed, observed in ((ids[0], 40, 44), (ids[1], 95, None))
        ],
    )
    # The last reading of sensor 102 before the forecast is at 23:40.
    readings = {
        ids[0]: {23: [50.0] * 12, 0: [44.0] * 12},
        ids[1]: {23: [90.0] * 9 + [None] * 3, 0: [None] * 12},
    }
    await connection.executemany(
        "INSERT INTO traffic.observed_speeds (hour_start, run_id, sensor_id, "
        "speeds_kmh) VALUES ($1, $2, $3, $4)",
        [
            (ISSUED - timedelta(hours=(24 - hour) % 24), run, sensor, speeds)
            for sensor, hours in readings.items()
            for hour, speeds in hours.items()
        ],
    )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings


@pytest.fixture(autouse=True)
def cache(memory_cache: dict[str, tuple[str, int]]) -> dict[str, tuple[str, int]]:
    return memory_cache


@pytest.fixture
def api(database: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as client:
        yield client


def get(api: TestClient, path: str, **params: Any) -> Any:
    response = api.get(f"{BASE}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def get_message(response: Any, status: int) -> str:
    assert response.status_code == status, response.text
    return response.json()["error"]["message"]


def test_model_states_its_versions_and_periods(api: TestClient) -> None:
    model = get(api, "/model")

    assert (model["model_version"], model["data_version"]) == ("1.0.0", "abc")
    assert model["source"]["region"] == "San Francisco Bay Area"
    assert model["source"]["label"] == "historical"
    # Dates are local, so the last test reading is still on 30 June.
    assert model["training_period"] == ["2017-01-01", "2017-05-07"]
    assert model["test_period"] == ["2017-05-25", "2017-06-30"]
    assert model["factors"]["all"][0]["label"] == "Latest speed"


def test_times_lists_every_issue_time_once(api: TestClient) -> None:
    times = get(api, "/times")

    assert times["issued_at"] == ["2017-06-14T00:00:00Z", "2017-06-14T00:30:00Z"]
    assert times["default_issued_at"] == times["issued_at"][0]
    assert times["horizons_minutes"] == HORIZONS


def test_network_lists_the_largest_slowdown_first(api: TestClient) -> None:
    snapshot = get(api, "/network", **AT, horizon=60)

    assert snapshot["target_at"] == "2017-06-14T01:00:00Z"
    first, second = snapshot["sensors"]
    assert (first["sensor_id"], first["speed_ratio"]) == ("101", 0.4)
    assert (first["latest_kmh"], first["observed_kmh"]) == (44, 44)
    # Readings without a usable value stay empty, and older ones count as latest.
    assert (second["latest_kmh"], second["observed_kmh"]) == (90, None)
    assert snapshot["summary"] == {
        "average_speed_kmh": 67.5,
        "average_latest_kmh": 67.0,
        "congested_sensors": 1,
        "compared_sensors": 1,
        "observed_congested_sensors": 1,
        "mean_absolute_error_kmh": 4.0,
    }


def test_limit_shortens_the_list_but_not_the_summary(api: TestClient) -> None:
    snapshot = get(api, "/network", **AT, limit=1)

    assert (snapshot["total"], len(snapshot["sensors"])) == (2, 1)
    assert snapshot["horizon_minutes"] == 30
    assert snapshot["summary"] == get(api, "/network", **AT)["summary"]


def test_time_can_be_given_in_any_zone(
    api: TestClient, cache: dict[str, tuple[str, int]]
) -> None:
    local = get(api, "/network", issued_at="2017-06-13T17:00:00-07:00")

    assert local == get(api, "/network", **AT)
    assert len(cache) == 1


def test_sensor_separates_past_forecast_and_outcome(api: TestClient) -> None:
    sensor = get(api, "/sensors/101", **AT)

    recent, afterwards = sensor["recent"], sensor["afterwards"]
    assert (len(recent), len(afterwards)) == (37, 24)
    assert recent[0] == {"time": "2017-06-13T21:00:00Z", "speed_kmh": None}
    assert recent[-1] == {"time": "2017-06-14T00:00:00Z", "speed_kmh": 44}
    assert afterwards[0]["time"] == "2017-06-14T00:05:00Z"
    assert afterwards[-1] == {"time": "2017-06-14T02:00:00Z", "speed_kmh": None}
    assert [row["horizon_minutes"] for row in sensor["forecasts"]] == HORIZONS
    assert sensor["forecasts"][0] == {
        "horizon_minutes": 15,
        "target_at": "2017-06-14T00:15:00Z",
        "speed_kmh": 40,
        "lower_kmh": 30,
        "upper_kmh": 50,
        "observed_kmh": 44,
    }


def test_sensor_without_forecasts_is_empty(api: TestClient) -> None:
    sensor = get(api, "/sensors/103", **AT)

    assert (sensor["forecasts"], sensor["free_flow_kmh"]) == ([], None)
    assert {row["speed_kmh"] for row in sensor["recent"]} == {None}


def test_accuracy_covers_all_segments_and_horizons(api: TestClient) -> None:
    accuracy = get(api, "/accuracy")

    for name in SEGMENTS:
        (model,) = accuracy[name]["models"]
        assert model["role"] == "selected"
        assert [row["mae_kmh"] for row in model["horizons"]] == [2.1234] * 4
        first = accuracy[name]["selected"][0]
        assert first["baseline"] == "last_value"
        assert first["improvement_interval"] == [17.96, 20.31]
        assert first["coverage"] == 0.79848
    assert accuracy["sensor_errors"][0]["highest_sensor_id"] == "102"


@pytest.mark.parametrize("path", ["/network", "/sensors/101"])
def test_unknown_time_is_not_found(api: TestClient, path: str) -> None:
    response = api.get(f"{BASE}{path}", params={"issued_at": "2017-06-14T00:10:00Z"})

    message = get_message(response, 404)
    assert message == "There are no forecasts issued at 2017-06-14T00:10:00+00:00"


def test_unknown_sensor_is_not_found(api: TestClient) -> None:
    response = api.get(f"{BASE}/sensors/999", params=AT)

    assert get_message(response, 404) == "There is no sensor 999"


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/network", {}),
        ("/network", {"issued_at": "yesterday"}),
        ("/network", {"issued_at": "2017-06-14T00:00:00"}),
        ("/network", {**AT, "horizon": 45}),
        ("/network", {**AT, "limit": 0}),
        ("/network", {**AT, "limit": 501}),
        ("/sensors/1'--", AT),
        ("/sensors/101", {}),
    ],
)
def test_invalid_parameters_are_rejected(
    client: TestClient, path: str, params: dict[str, Any]
) -> None:
    response = client.get(f"{BASE}{path}", params=params)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unprocessable_entity"


@pytest.mark.parametrize(("path", "params"), REQUESTS)
def test_repeated_request_is_served_from_the_cache(
    api: TestClient,
    cache: dict[str, tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    params: dict[str, Any],
) -> None:
    first = get(api, path, **params)
    monkeypatch.setattr(
        "app.services.forecasts.open_connection",
        lambda *_: pytest.fail("The database was read again"),
    )

    assert get(api, path, **params) == first
    ((key, (_, seconds)),) = cache.items()
    assert key.startswith("cityflow:forecasts:")
    assert seconds == Settings().analytics_cache_seconds


@pytest.mark.parametrize(("path", "params"), REQUESTS)
def test_forecasts_work_without_redis(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, path: str, params: dict[str, Any]
) -> None:
    for operation in ("read_cache", "write_cache"):
        monkeypatch.setattr(
            f"app.services.cache.{operation}",
            AsyncMock(side_effect=RedisConnectionError()),
        )

    get(api, path, **params)


async def leave_empty(connection: asyncpg.Connection) -> None:
    """A database to which the data pipeline has never written."""


@pytest.mark.parametrize("prepare", [create_tables, leave_empty])
def test_missing_forecasts_are_reported(
    prepare: Any, cache: dict[str, tuple[str, int]]
) -> None:
    with (
        create_test_database(prepare) as settings,
        TestClient(create_app(settings)) as api,
    ):
        for path, params in REQUESTS:
            response = api.get(f"{BASE}{path}", params=params)
            assert get_message(response, 503) == "Forecasts have not been loaded"
    assert cache == {}


@pytest.mark.parametrize(("path", "params"), REQUESTS)
def test_unavailable_database_is_reported(
    settings: Settings, path: str, params: dict[str, Any]
) -> None:
    offline = settings.model_copy(
        update={"postgres_port": 1, "analytics_timeout_seconds": 0.5}
    )
    with TestClient(create_app(offline)) as client:
        response = client.get(f"{BASE}{path}", params=params)

    assert get_message(response, 503) == "Forecasts are temporarily unavailable"


def test_levels_compare_the_model_with_a_baseline(api: TestClient) -> None:
    results = get(api, "/levels")

    assert [level["from_ratio"] for level in results["levels"]] == [0, 0.5, 0.7, 0.85]
    assert [row["horizon_minutes"] for row in results["horizons"]] == HORIZONS
    first = results["horizons"][0]
    assert sum(map(sum, first["model"]["matrix"])) == first["windows"]
    assert first["baseline"]["label"] == "Last value"
    assert first["model"]["recall"]["severe"] == 0.666667
    assert first["model"]["precision"]["free"] is None
    assert first["average_recall_difference"] == [0.01, 0.03]


def test_missing_level_results_are_reported(api: TestClient, database: Settings) -> None:
    from test_digital_twin import execute

    rows = execute(database, "DELETE FROM traffic.forecast_level_results RETURNING *")
    try:
        assert "congestion level" in get_message(api.get(f"{BASE}/levels"), 503)
    finally:
        execute(
            database,
            "INSERT INTO traffic.forecast_level_results (run_id, results) VALUES ($1, $2)",
            rows[0]["run_id"],
            rows[0]["results"],
        )


def test_comparison_names_the_model_in_use(api: TestClient) -> None:
    results = get(api, "/comparison")

    assert (results["in_use"], results["reference"]) == ("XGBoost", "XGBoost")
    assert results["chosen"] == "XGBoost"
    assert [model["in_use"] for model in results["models"]] == [True, False]
    tree, network = results["models"]
    assert network["family"] == "neural_network" and network["training_runs"] == 3
    assert [row["horizon_minutes"] for row in network["horizons"]] == HORIZONS
    first = network["horizons"][0]
    assert first["all"]["mae_spread_kmh"] == 0.02 and first["all"]["coverage"] == 0.79
    assert first["recall"]["slow"] is None and first["average_recall"] == 0.69
    assert network["size"]["megabytes"] == 0.12
    assert network["size"]["training_minutes"] == 20.5
    assert tree["size"] is None and tree["horizons"][0]["all"]["coverage"] is None
    difference = results["differences"][0]
    assert difference["test"]["verdict"] == "worse"
    assert difference["horizons"][0]["interval"] == [-6, -3]


def test_missing_comparison_is_reported(api: TestClient, database: Settings) -> None:
    from test_digital_twin import execute

    table = "traffic.forecast_model_comparisons"
    rows = execute(database, f"DELETE FROM {table} RETURNING *")
    try:
        message = get_message(api.get(f"{BASE}/comparison"), 503)
        assert message == "The comparison of all models has not been loaded"
    finally:
        execute(
            database,
            f"INSERT INTO {table} (run_id, version, results) VALUES ($1, $2, $3)",
            rows[0]["run_id"],
            rows[0]["version"],
            rows[0]["results"],
        )
