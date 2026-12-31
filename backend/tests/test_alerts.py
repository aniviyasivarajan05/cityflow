import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from database import create_test_database
from test_digital_twin import execute
from test_network import CITY, create_tables
from test_network import fill as fill_network

BASE = "/api/v1/alerts"
HISTORICAL = {"source": "historical_replay"}
SIMULATED = {"source": "simulated"}
FIRST = datetime(2017, 6, 1, 5, 0, tzinfo=UTC)  # Still 31 May in California
LIMITS = {"deviation": 6, "fall": 0.2, "usual_congestion": 0.02, "readings": 3}
DETAILS = {
    "historical_replay": {
        "method": "rules",
        "limits": LIMITS,
        "time_zone": "America/Los_Angeles",
        "local_dates": ["2017-05-25", "2017-06-30"],
        "data": {
            "name": "PEMS-BAY",
            "licence": "CC BY 4.0",
            "licence_url": "https://licence.test",
            "source_url": "https://source.test",
        },
        "evaluation": {
            "artificial_events": 100,
            "share_found": 0.66,
            "median_delay_minutes": 15,
            "alerts_per_sensor_day": 0.14,
            "by_size": {"small": 0.4, "medium": 0.7, "large": 0.9},
        },
        "methods": {
            name: {"share_found": 0.5, "alerts_per_sensor_day": 0.1}
            for name in ("rules", "forest", "combined")
        },
    },
    "simulated": {
        "method": "rules",
        "limits": {"deviation": 5, "loss": 0.3},
        "days": [201, 202],
        "normal_days": 10,
        "evaluation": {"found": 9, "missed": 6, "false": 4},
    },
}
SPEEDS = {"actual_kmh": [100, None], "normal_kmh": [101, 102], "normal_low_kmh": [90, 91]}
INSERT = """
INSERT INTO alerts.alerts (source, key, kind, severity, level, started_at, detected_at, ended_at,
    simulated_day, start_minute, detected_minute, end_minute, place, location, places, reason,
    figures, series)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13,
    ST_SetSRID(ST_MakePoint(-121.9, 37.3), 4326), $14, 'The speed fell.', $15, $16)
"""


async def fill(connection: asyncpg.Connection) -> None:
    """Five alerts of the replay, an hour apart, and two of simulated days."""
    await fill_network(connection)
    for source, details in DETAILS.items():
        await connection.execute(
            "INSERT INTO alerts.sources (source, version, details) VALUES ($1, 'v1', $2)",
            source,
            json.dumps(details),
        )
    kinds = ["sudden_drop", "sudden_drop", "unusual_congestion", "missing_data", "stuck_sensor"]
    severities = ["low", "high", "medium", "high", "low"]
    for number, (kind, severity) in enumerate(zip(kinds, severities, strict=True)):
        start = FIRST + number * timedelta(hours=1)
        await connection.execute(
            INSERT,
            "historical_replay",
            str(number),
            kind,
            severity,
            "severe" if number < 3 else None,
            start,
            start + timedelta(minutes=15),
            start + timedelta(minutes=30),
            *[None] * 4,
            f"Sensor {number}",
            json.dumps(
                [
                    {
                        "id": "101",
                        "name": "Freeway 101 north, sensor 101",
                        "started_at": start.isoformat(),
                        "ended_at": start.isoformat(),
                        "latitude": 37.3,
                        "longitude": -121.9,
                    }
                ]
            ),
            json.dumps({"places": 1, "duration_minutes": 30, "lowest_speed_kmh": 20.5}),
            json.dumps({"times": [start.isoformat()] * 2, **SPEEDS}),
        )
    road = await connection.fetchval("SELECT min(id) FROM network.segments")
    for day in (201, 202):
        await connection.execute(
            INSERT,
            "simulated",
            str(day),
            "sudden_drop",
            "medium",
            "congested",
            None,
            None,
            None,
            day,
            600,
            615,
            630,
            "High Road",
            json.dumps(
                [{"id": str(road), "name": "High Road", "start_minute": 600, "end_minute": 630}]
            ),
            json.dumps({"places": 1, "duration_minutes": 30}),
            json.dumps({"minutes": [600, 615], **SPEEDS}),
        )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings.model_copy(update={"city_name": CITY})


@pytest.fixture
def api(database: Settings) -> Iterator[TestClient]:
    execute(database, "UPDATE alerts.alerts SET status = 'new', status_changed_at = NULL")
    execute(database, "DELETE FROM alerts.status_changes")
    with TestClient(create_app(database)) as client:
        yield client


def get(api: TestClient, path: str = "", expected: int = 200, **params: Any) -> Any:
    response = api.get(f"{BASE}{path}", params=params)
    assert response.status_code == expected, response.text
    return response.json()


def change(api: TestClient, number: str, expected: int = 200, **values: Any) -> Any:
    response = api.post(f"{BASE}/{number}/status", json=values)
    assert response.status_code == expected, response.text
    return response.json()


def get_places(answer: Any) -> list[str]:
    return [alert["place"] for alert in answer["alerts"]]


def test_info_keeps_the_sources_apart(api: TestClient) -> None:
    replay, simulated = get(api, "/info")["sources"]
    assert (replay["label"], simulated["label"]) == (
        "Historical replay, 2017",
        "Simulated traffic",
    )
    assert replay["total"] == 5 and simulated["total"] == 2
    assert replay["counts"]["kind"] == {
        "sudden_drop": 2,
        "unusual_congestion": 1,
        "missing_data": 1,
        "stuck_sensor": 1,
    }
    assert replay["counts"]["status"]["new"] == 5
    assert replay["historical"]["by_size"]["large"] == 0.9 and replay["simulated"] is None
    assert replay["first_date"] == "2017-05-25" and simulated["first_date"] is None
    assert simulated["simulated"]["incidents"] == 15
    assert simulated["simulated_days"] == [201, 202]
    assert replay["data"]["licence"] == "CC BY 4.0" and simulated["data"] is None


def test_the_list_is_paged_with_the_newest_first(api: TestClient) -> None:
    first = get(api, **HISTORICAL, limit=2)
    second = get(api, **HISTORICAL, limit=2, offset=2)
    last = get(api, **HISTORICAL, limit=2, offset=4)
    assert first["total"] == second["total"] == 5
    assert get_places(first) + get_places(second) + get_places(last) == [
        f"Sensor {number}" for number in (4, 3, 2, 1, 0)
    ]
    assert get(api, **HISTORICAL, offset=50)["alerts"] == []


def test_alerts_can_be_sorted_by_severity(api: TestClient) -> None:
    found = [a["severity"] for a in get(api, **HISTORICAL, sort="severity")["alerts"]]
    assert found == ["high", "high", "medium", "low", "low"]


@pytest.mark.parametrize(
    ("filters", "numbers"),
    [
        ({"kind": "sudden_drop"}, [1, 0]),
        ({"kind": ["sudden_drop", "stuck_sensor"], "severity": "low"}, [4, 0]),
        ({"status": "confirmed"}, []),
        ({"status": ["new", "closed"], "severity": "medium"}, [2]),
        # Local dates: the first two alerts are still on 31 May.
        ({"start_date": "2017-06-01"}, [4, 3, 2]),
        ({"end_date": "2017-05-31"}, [1, 0]),
        ({"start_date": "2017-05-31", "end_date": "2017-05-31", "severity": "high"}, [1]),
    ],
)
def test_filters_apply_to_the_list_and_the_map(
    api: TestClient, filters: dict[str, Any], numbers: list[int]
) -> None:
    listed = get(api, **HISTORICAL, **filters)
    points = get(api, "/points", **HISTORICAL, **filters)["points"]
    assert get_places(listed) == [point["place"] for point in points]
    assert get_places(listed) == [f"Sensor {number}" for number in numbers]
    assert listed["total"] == len(numbers)


def test_simulated_alerts_have_a_day_and_no_date(api: TestClient) -> None:
    listed = get(api, **SIMULATED, simulated_day=202)
    assert listed["total"] == 1 and listed["time_zone"] is None
    alert = listed["alerts"][0]
    assert (alert["simulated_day"], alert["started_at"]) == (202, None)
    assert (alert["start_time"], alert["detected_time"], alert["end_time"]) == (
        "10:00",
        "10:15",
        "10:30",
    )
    details = get(api, f"/{alert['id']}")
    assert details["sites"][0]["geometry"]["type"] == "LineString"
    assert [point["time"] for point in details["series"]] == ["10:00", "10:15"]
    assert details["interval_minutes"] == 15


def test_details_explain_an_alert(api: TestClient) -> None:
    alert = get(api, **HISTORICAL, kind="unusual_congestion")["alerts"][0]
    details = get(api, f"/{alert['id']}")
    assert {name: details[name] for name in alert} == alert
    assert details["reason"] == "The speed fell."
    assert details["detection_minutes"] == 15
    assert details["sites"][0]["name"] == "Freeway 101 north, sensor 101"
    assert details["series"][1]["actual_kmh"] is None
    assert details["series"][0]["normal_low_kmh"] == 90
    assert details["history"] == []


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"source": "live"},
        {**HISTORICAL, "kind": "accident"},
        {**HISTORICAL, "limit": 0},
        {**HISTORICAL, "limit": 101},
        {**HISTORICAL, "offset": -1},
        {**HISTORICAL, "sort": "place"},
        {**HISTORICAL, "start_date": "2017-06-02", "end_date": "2017-06-01"},
        {**HISTORICAL, "simulated_day": 201},
        {**SIMULATED, "start_date": "2017-06-02"},
    ],
)
def test_wrong_parameters_are_refused(api: TestClient, params: dict[str, Any]) -> None:
    assert get(api, expected=422, **params)["error"]["message"]


def test_a_status_change_is_written_to_the_history(api: TestClient) -> None:
    number = get(api, **HISTORICAL)["alerts"][0]["id"]
    changed = change(api, number, status="confirmed", note="  Seen on the map  ")
    assert changed["status"] == "confirmed"
    change(api, number, status="closed", expected_status="confirmed")
    reopened = change(api, number, status="new")
    history = reopened["history"]
    assert [(c["from_status"], c["to_status"], c["note"]) for c in history] == [
        ("closed", "new", None),
        ("confirmed", "closed", None),
        ("new", "confirmed", "Seen on the map"),
    ]
    # Nobody is named, because there are no accounts.
    assert set(history[0]) == {"from_status", "to_status", "note", "changed_at"}
    assert get(api, f"/{number}")["history"] == history


def test_a_change_based_on_an_old_status_is_refused(api: TestClient) -> None:
    number = get(api, **HISTORICAL)["alerts"][0]["id"]
    change(api, number, status="dismissed", expected_status="new")
    answer = change(api, number, 409, status="confirmed", expected_status="new")
    assert "dismissed in the meantime" in answer["error"]["message"]
    answer = change(api, number, 409, status="dismissed")
    assert "already" in answer["error"]["message"]
    assert len(get(api, f"/{number}")["history"]) == 1


def test_simultaneous_changes_are_not_lost(database: Settings, api: TestClient) -> None:
    from app.schemas.alerts import StatusRequest
    from app.services.alerts import StatusConflictError, change_status

    number = get(api, **HISTORICAL)["alerts"][0]["id"]

    async def run() -> list[object]:
        async with asyncpg.create_pool(
            host=database.postgres_host,
            port=database.postgres_port,
            user=database.postgres_user,
            password=database.postgres_password.get_secret_value(),
            database=database.postgres_db,
            min_size=1,
            max_size=4,
        ) as pool:
            requests = [
                StatusRequest(status=status, expected_status="new")
                for status in ("confirmed", "dismissed", "closed", "confirmed")
            ]
            return await asyncio.gather(
                *(change_status(pool, database, number, r) for r in requests),
                return_exceptions=True,
            )

    results = asyncio.run(run())
    assert sum(isinstance(result, StatusConflictError) for result in results) == 3
    assert len(get(api, f"/{number}")["history"]) == 1


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"status": "deleted"},
        {"status": "confirmed", "note": "   "},
        {"status": "confirmed", "note": "x" * 501},
        {"status": "confirmed", "note": "a\u0000b"},
        {"status": "confirmed", "expected_status": "open"},
    ],
)
def test_wrong_changes_are_refused(api: TestClient, values: dict[str, Any]) -> None:
    number = get(api, **HISTORICAL)["alerts"][0]["id"]
    change(api, number, 422, **values)
    assert get(api, f"/{number}")["status"] == "new"


def test_unknown_alerts(api: TestClient) -> None:
    get(api, f"/{uuid4()}", 404)
    get(api, "/first", 422)
    change(api, str(uuid4()), 404, status="closed")


def test_an_empty_database_is_reported() -> None:
    with (
        create_test_database(create_tables) as settings,
        TestClient(create_app(settings)) as client,
    ):
        for path, params in (("/info", {}), ("", HISTORICAL), (f"/{uuid4()}", {})):
            response = client.get(f"{BASE}{path}", params=params)
            assert response.status_code == 503
            assert response.json()["error"]["message"] == "Alerts have not been loaded"
