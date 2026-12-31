import asyncio
import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from database import create_test_database
from test_network import CITY
from test_network import fill as fill_network

BASE = "/api/v1/simulation"
SHA256 = "abcdef0123456789"
ASSUMPTION = {
    "key": "demand.daily_trips",
    "label": "Trips",
    "value": 1000,
    "basis": "assumed",
    "reason": "For the test",
    "source": None,
    "source_title": None,
}
RESULTS = {
    "network": {
        "study_area": {"longitude": 76.2, "latitude": 10.5, "radius_m": 500},
        "matching": {"segments": 3, "length_km": 0.6, "matched_length_share": 2 / 3},
    },
    "seeds": [{"demand": {"trips": 990}}, {"demand": {"trips": 1010}}],
    "roads": {"without_traffic": 1},
    "congestion_ratio": 0.7,
}
# Segment, vehicles, speed, share of free flow. The last one has too few vehicles.
STATES = ((1000, 40.0, 20.0, 0.5), (1001, 4.9, 38.0, 0.95))


async def fill(connection: asyncpg.Connection) -> None:
    """Two intervals from 06:00 on two of the three segments."""
    await fill_network(connection)
    network = await connection.fetchval("SELECT id FROM network.networks")
    run = await connection.fetchval(
        "INSERT INTO simulation.runs (network_id, network_sha256, version, program, "
        "start_minute, end_minute, interval_minutes, few_vehicles, assumptions, results) "
        "VALUES ($1, $2, 'v1', 'Eclipse SUMO 1', 360, 390, 15, 5, $3, $4) RETURNING id",
        network,
        SHA256,
        json.dumps([ASSUMPTION]),
        json.dumps(RESULTS),
    )
    for seed in (1, 2):
        await connection.execute(
            "INSERT INTO simulation.seed_runs VALUES ($1, $2, 1000, 998, 2, 5, 3, 1, 0, 60)",
            run,
            seed,
        )
    for segment, free_flow, problem in (
        (1000, 40.0, None),
        (1001, 40.0, None),
        (2000, None, "inside a joined junction"),
    ):
        await connection.execute(
            "INSERT INTO simulation.segments VALUES ($1, $2, $3, $4, $5)",
            run,
            network,
            segment,
            free_flow,
            problem,
        )
    for minute in (360, 375):
        await connection.execute(
            "INSERT INTO simulation.network_intervals "
            "VALUES ($1, $2, 25.04, 1.5, 100, 10, 20, 2, 0.25, 0.05)",
            run,
            minute,
        )
        for segment, vehicles, speed, ratio in STATES:
            await connection.execute(
                "INSERT INTO simulation.segment_intervals "
                "VALUES ($1, $2, $3, $4, 2, $5, 1.5, $6, 0.5, 0.1, 12, 2)",
                run,
                minute,
                segment,
                vehicles,
                speed,
                ratio,
            )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings.model_copy(update={"city_name": CITY})


@pytest.fixture(autouse=True)
def cache(memory_cache: dict[str, tuple[str, int]]) -> dict[str, tuple[str, int]]:
    return memory_cache


@pytest.fixture
def api(database: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as client:
        yield client


def get(api: TestClient, path: str) -> Any:
    response = api.get(BASE + path)
    assert response.status_code == 200, response.text
    return response.json()


def test_info_describes_the_run_as_simulated(api: TestClient) -> None:
    info = get(api, "/info")
    assert info["kind"] == "simulated"
    assert (info["first_time"], info["last_time"]) == ("06:00", "06:15")
    assert info["trips_per_seed"] == 1000
    assert info["area"]["matched_length_share"] == 0.6667
    assert info["assumptions"] == [ASSUMPTION]
    assert [seed["never_entered"] for seed in info["seeds"]] == [2, 2]
    assert [interval["time"] for interval in info["intervals"]] == ["06:00", "06:15"]
    assert info["intervals"][0]["speed_kmh"] == {"mean": 25.0, "sd": 1.5}


def test_roads_have_a_shape_and_the_reason_for_missing_results(api: TestClient) -> None:
    roads = {road["id"]: road for road in get(api, "/roads")["roads"]}
    assert set(roads) == {1000, 1001, 2000}
    assert len(roads[1000]["geometry"]["coordinates"]) == 2
    assert roads[1000]["problem"] is None
    assert roads[2000]["free_flow_kmh"] is None
    assert roads[2000]["problem"] == "inside a joined junction"


def test_network_hides_speeds_of_roads_with_too_few_vehicles(api: TestClient) -> None:
    state = get(api, "/network?time=06:15")
    assert (state["time"], state["until"]) == ("06:15", "06:30")
    busy, quiet = state["segments"]
    assert (busy["status"], busy["speed_kmh"], busy["speed_ratio"]) == ("speed", 20, 0.5)
    assert (quiet["status"], quiet["speed_kmh"], quiet["speed_ratio"]) == (
        "few_vehicles",
        None,
        None,
    )
    assert quiet["vehicles"] == 4.9
    assert state["judged_segments"] == 1
    assert [(road["id"], road["name"]) for road in state["slowest"]] == [(1000, "M.G. Road")]


@pytest.mark.parametrize("time", ["05:45", "06:30", "06:10", "25:00", "6:00", "noon", ""])
def test_network_refuses_other_times(api: TestClient, time: str) -> None:
    response = api.get(f"{BASE}/network", params={"time": time})
    assert response.status_code == 422
    assert response.json()["error"]["message"]


def test_the_valid_times_are_named(api: TestClient) -> None:
    message = api.get(f"{BASE}/network?time=06:30").json()["error"]["message"]
    assert message == "The time must be from 06:00 to 06:15 in steps of 15 minutes"


def test_segment_day_has_the_spread(api: TestClient) -> None:
    day = get(api, "/segments/1000")
    assert (day["name"], day["free_flow_kmh"], day["oneway"]) == ("M.G. Road", 40, False)
    first = day["intervals"][0]
    assert first["speed_kmh"] == {"mean": 20, "sd": 1.5}
    assert first["queue_vehicles"] == {"mean": 0.5, "sd": 0.1}
    quiet = get(api, "/segments/1001")["intervals"][0]
    assert quiet["speed_kmh"] == {"mean": None, "sd": None}
    assert quiet["vehicles"]["mean"] == 4.9


def test_segment_without_results_keeps_the_reason(api: TestClient) -> None:
    day = get(api, "/segments/2000")
    assert day["intervals"] == []
    assert day["problem"] == "inside a joined junction"


@pytest.mark.parametrize(("segment", "status"), [("999", 404), ("0", 422), ("x", 422)])
def test_unknown_segments_are_refused(api: TestClient, segment: str, status: int) -> None:
    assert api.get(f"{BASE}/segments/{segment}").status_code == status


def test_responses_are_cached(
    api: TestClient, cache: dict[str, tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = get(api, "/network?time=06:00")
    [key] = cache
    assert key.startswith(f"cityflow:simulation:2:{CITY}:v1-")
    assert key.endswith(":network:06:00")
    monkeypatch.setattr("app.services.simulation.read_network", AsyncMock())
    assert get(api, "/network?time=06:00") == first


def test_replaced_results_are_not_mixed_with_cached_ones(
    api: TestClient, database: Settings
) -> None:
    paths = ("/info", "/roads", "/network?time=06:00", "/segments/1000")
    assert {get(api, path)["version"] for path in paths} == {"v1"}
    change = "UPDATE simulation.runs SET version = $1"
    execute(database, change, "v2")
    try:
        assert {get(api, path)["version"] for path in paths} == {"v2"}
    finally:
        execute(database, change, "v1")


@pytest.mark.parametrize("path", ["/info", "/roads", "/network?time=06:00", "/segments/1000"])
def test_missing_results_are_reported(
    database: Settings, cache: dict[str, tuple[str, int]], path: str
) -> None:
    other = database.model_copy(update={"city_name": "Elsewhere"})
    with TestClient(create_app(other)) as api:
        response = api.get(BASE + path)
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Simulated traffic has not been loaded"
    assert not cache


def execute(database: Settings, statement: str, *values: Any) -> None:
    async def run() -> None:
        connection = await asyncpg.connect(
            host=database.postgres_host,
            port=database.postgres_port,
            user=database.postgres_user,
            password=database.postgres_password.get_secret_value(),
            database=database.postgres_db,
        )
        try:
            await connection.execute(statement, *values)
        finally:
            await connection.close()

    asyncio.run(run())


def test_results_of_an_earlier_network_are_not_shown(database: Settings) -> None:
    change = "UPDATE network.networks SET sha256 = $1"
    execute(database, change, "newer")
    try:
        with TestClient(create_app(database)) as api:
            assert api.get(f"{BASE}/info").status_code == 503
    finally:
        execute(database, change, SHA256)


def test_no_response_calls_the_data_live(api: TestClient) -> None:
    text = json.dumps(
        {
            path: definition
            for path, definition in api.get("/openapi.json").json()["paths"].items()
            if path.startswith(BASE)
        }
    ).lower()
    assert not any(word in text for word in ("real-time", '"live', " live ", "current"))
