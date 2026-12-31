import asyncio
import json
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.digital_twin import Closure
from app.services import digital_twin
from app.services.digital_twin import WORKER_KEY, find_isolated
from database import create_test_database
from test_network import CITY
from test_network import fill as fill_network

BASE = "/api/v1/digital-twin"
SHA256 = "abcdef0123456789"
SETTINGS = {
    "program": "Eclipse SUMO 1.29.0",
    "limits": {
        "most_closed_roads": 2,
        "shortest_closure_minutes": 15,
        "longest_closure_minutes": 60,
        "shortest_window_minutes": 30,
        "longest_window_minutes": 90,
        "earliest_time": "06:30",
        "latest_time": "21:30",
        "largest_isolated_share": 0.05,
    },
    "runs": {
        "seeds": [1, 2, 3],
        "warm_up_minutes": 20,
        "clearing_minutes": 20,
        "time_limit_minutes": 30,
    },
    "informed_share": 0.7,
    "levels": [
        {"key": key, "label": label, "description": "For the test", "centre_trips": trips}
        for key, label, trips in (("standard", "Standard", 0), ("busy_centre", "Busy centre", 9))
    ],
}
# Two roads in both directions, and a one-way road back that nothing depends on
GRAPH = {
    "arcs": [[1000, 0, 1], [1000, 1, 1], [1001, 0, 1], [1001, 1, 1], [2000, 0, 1]],
    "links": [[0, 2], [2, 3], [3, 1], [1, 0], [0, 1], [2, 4], [4, 1], [3, 4]],
}
REQUEST = {
    "name": " Eastern road ",
    "closures": [{"segment_id": 2000}],
    "closure_start": "17:00",
    "closure_end": "17:30",
    "window_start": "17:00",
    "window_end": "18:00",
    "level": "standard",
}
SPREAD = {"mean": 1.0, "sd": 0.5}
DIFFERENCE = {"before": SPREAD, "after": SPREAD, "change": SPREAD, "clear": True, "seeds": 3}
FIGURES = (
    "travel_s",
    "delay_s",
    "distance_m",
    "travel_with_unfinished_s",
    "queue_m",
    "standing",
    "not_completed",
    "trips",
    "compared_trips",
)
OUTCOMES = ("finished", "unfinished", "never_entered", "cannot_start", "cannot_reach")
RESULTS = {
    "figures": dict.fromkeys(FIGURES, DIFFERENCE)
    | {
        "outcomes": dict.fromkeys(OUTCOMES, DIFFERENCE),
        "problems": dict.fromkeys(("teleported", "overlaps", "gridlock_minutes"), DIFFERENCE),
    },
    "gained": [1000],
    "lost": [],
    "junctions": [
        {"junction_id": 1, "roads": ["A"], "longitude": 76.2, "latitude": 10.5} | DIFFERENCE
    ],
    "seeds": [{"seed": 1, "trips": 9, "not_completed_before": 0, "not_completed_after": 2}],
    "isolated": {"segments": [], "length_m": 0, "share": 0.0},
    "ring_vehicles_per_hour": 1300,
}


class MemoryQueue:
    """Stands in for Redis."""

    def __init__(self) -> None:
        self.entries: list[str] = []
        self.values: set[str] = set()
        self.broken = False

    async def __aenter__(self) -> "MemoryQueue":
        if self.broken:
            raise ConnectionError
        return self

    async def __aexit__(self, *error: object) -> None:
        return None

    async def exists(self, key: str) -> int:
        return int(key in self.values)

    async def rpush(self, key: str, value: str) -> None:
        assert key == digital_twin.QUEUE_KEY
        self.entries.append(value)


async def fill(connection: asyncpg.Connection) -> None:
    await fill_network(connection)
    await connection.execute(
        "INSERT INTO simulation.twin_settings (network_id, network_sha256, version, settings, "
        "graph) SELECT id, $1, 'v1', $2, $3 FROM network.networks",
        SHA256,
        json.dumps(SETTINGS),
        json.dumps(GRAPH),
    )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings.model_copy(update={"city_name": CITY})


def execute(settings: Settings, statement: str, *values: Any) -> list[asyncpg.Record]:
    async def run() -> list[asyncpg.Record]:
        connection = await asyncpg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
            database=settings.postgres_db,
        )
        try:
            return await connection.fetch(statement, *values)
        finally:
            await connection.close()

    return asyncio.run(run())


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> MemoryQueue:
    queue = MemoryQueue()
    queue.values.add(WORKER_KEY)
    monkeypatch.setattr(digital_twin, "open_redis", lambda settings: queue)
    return queue


@pytest.fixture
def api(database: Settings, queue: MemoryQueue) -> Iterator[TestClient]:
    execute(database, "DELETE FROM simulation.scenarios")
    with TestClient(create_app(database)) as client:
        yield client


def create(api: TestClient, status: int = 201, **values: Any) -> Any:
    response = api.post(f"{BASE}/scenarios", json=REQUEST | values)
    assert response.status_code == status, response.text
    return response.json()


def finish(database: Settings, number: str) -> None:
    execute(
        database,
        "UPDATE simulation.scenarios SET state = 'finished', results = $2, seconds = 300, "
        "baseline_reused = false, finished_at = now(), progress = 1 WHERE id = $1",
        number,
        json.dumps(RESULTS),
    )
    execute(
        database,
        "INSERT INTO simulation.scenario_segments VALUES "
        "($1, 1000, 100, 150, 5, true, 20, 15, 1, 2, 0.5, true)",
        number,
    )


def test_info_describes_levels_and_limits(api: TestClient, database: Settings) -> None:
    info = api.get(f"{BASE}/info").json()
    assert info["kind"] == "simulated"
    assert info["program"] == "Eclipse SUMO 1.29.0"
    assert info["version"] == "v1"
    assert [level["label"] for level in info["levels"]] == ["Standard", "Busy centre"]
    assert info["seeds"] == 3
    assert info["limits"]["most_closed_roads"] == 2
    assert info["levels"][0]["seconds_per_minute"] is None

    # 300 seconds for 60 minutes, the warm-up and the time after the window
    finish(database, create(api)["scenario"]["id"])
    info = api.get(f"{BASE}/info").json()
    assert info["levels"][0]["seconds_per_minute"] == 3.0


def test_info_works_with_settings_that_name_no_program(
    api: TestClient, database: Settings
) -> None:
    change = "UPDATE simulation.twin_settings SET settings = "
    execute(database, change + "settings - 'program'")
    try:
        assert api.get(f"{BASE}/info").json()["program"] is None
    finally:
        execute(database, change + "$1", json.dumps(SETTINGS))


def test_roads_name_their_directions(api: TestClient) -> None:
    roads = {road["id"]: road for road in api.get(f"{BASE}/roads").json()["roads"]}
    assert roads[1000]["directions"] == ["forward", "backward"]
    assert roads[2000]["directions"] == ["forward"]
    assert len(roads[2000]["geometry"]["coordinates"]) >= 2


def test_a_scenario_is_queued_and_not_run_by_the_api(
    api: TestClient, queue: MemoryQueue
) -> None:
    created = create(api)
    scenario = created["scenario"]
    assert created["reused"] is False
    assert scenario["name"] == "Eastern road"
    assert (scenario["state"], scenario["progress"]) == ("queued", 0)
    assert scenario["closures"] == [{"segment_id": 2000, "direction": "both"}]
    assert (scenario["closure_start"], scenario["window_end"]) == ("17:00", "18:00")
    assert queue.entries == [scenario["id"]]


def test_an_identical_scenario_is_reused(
    api: TestClient, database: Settings, queue: MemoryQueue
) -> None:
    first = create(api)["scenario"]["id"]
    # Closing the only direction of a one-way road is the same closure.
    closures = [{"segment_id": 2000, "direction": "forward"}]
    again = create(api, 200, name="Other name", closures=closures)
    assert again["reused"] is True
    assert again["scenario"]["id"] == first
    finish(database, first)
    assert create(api, 200)["scenario"]["state"] == "finished"
    assert queue.entries == [first]
    assert create(api, level="busy_centre")["reused"] is False


def test_a_failed_scenario_can_run_again(api: TestClient, database: Settings) -> None:
    first = create(api)["scenario"]["id"]
    execute(database, "UPDATE simulation.scenarios SET state = 'failed', error = 'Stopped'")
    assert create(api)["scenario"]["id"] != first


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"level": "calm"}, "demand level is unknown"),
        ({"closures": [{"segment_id": 7}]}, "outside the study area"),
        ({"closures": [{"segment_id": 2000}] * 2}, "more than once"),
        ({"closures": [{"segment_id": n} for n in (1, 2, 3)]}, "At most 2 road segments"),
        ({"closures": [{"segment_id": 2000, "direction": "backward"}]}, "one-way road"),
        ({"closure_end": "17:20"}, "steps of 15 minutes"),
        ({"closure_end": "17:00"}, "later than the start"),
        ({"closure_end": "18:15"}, "within the time window"),
        ({"window_end": "19:00"}, "time window must last from 30 to 90 minutes"),
        ({"closure_end": "18:15", "window_end": "18:30"}, "closure must last from 15 to 60"),
        (
            {
                "window_start": "06:00",
                "window_end": "07:00",
                "closure_start": "06:00",
                "closure_end": "07:00",
            },
            "between 06:30 and 21:30",
        ),
        ({"closures": [{"segment_id": 1001}]}, "at most 5% is possible"),
    ],
)
def test_wrong_scenarios_are_explained(
    api: TestClient, queue: MemoryQueue, change: dict[str, Any], message: str
) -> None:
    error = create(api, 422, **change)["error"]
    assert message in error["message"]
    assert queue.entries == []


@pytest.mark.parametrize(
    "change", [{"name": "  "}, {"closures": []}, {"window_start": "5 pm"}, {"name": "a" * 101}]
)
def test_malformed_requests_are_refused(api: TestClient, change: dict[str, Any]) -> None:
    assert create(api, 422, **change)["error"]["code"]


def test_isolated_roads_are_found() -> None:
    assert find_isolated([Closure(segment_id=2000)], GRAPH) == []
    # Nothing is connected any more without the first road.
    assert find_isolated([Closure(segment_id=1000)], GRAPH) == [1001, 2000]
    assert find_isolated([Closure(segment_id=1001)], GRAPH) == [2000]
    assert find_isolated([Closure(segment_id=1001, direction="backward")], GRAPH) == []


def test_only_some_scenarios_can_wait(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(digital_twin, "MOST_WAITING", 1)
    create(api)
    assert "already waiting" in create(api, 409, level="busy_centre")["error"]["message"]


def test_nothing_is_added_without_the_queue(api: TestClient, queue: MemoryQueue) -> None:
    queue.broken = True
    assert "queue" in create(api, 503)["error"]["message"]
    content = api.get(f"{BASE}/scenarios").json()
    assert content == {
            "version": "v1",
            "worker": {"state": "unknown"},
            "scenarios": [],
        }


def test_the_list_reports_a_missing_worker(api: TestClient, queue: MemoryQueue) -> None:
    create(api)
    create(api, level="busy_centre", name="Second")
    content = api.get(f"{BASE}/scenarios").json()
    assert content["worker"]["state"] == "running"
    assert [row["name"] for row in content["scenarios"]] == ["Second", "Eastern road"]
    queue.values.clear()
    assert api.get(f"{BASE}/scenarios").json()["worker"]["state"] == "stopped"


def test_results_are_returned_once_finished(api: TestClient, database: Settings) -> None:
    number = create(api)["scenario"]["id"]
    assert api.get(f"{BASE}/scenarios/{number}").json()["results"] is None
    finish(database, number)
    details = api.get(f"{BASE}/scenarios/{number}").json()
    assert details["kind"] == "simulated"
    assert details["scenario"]["outdated"] is False
    results = details["results"]
    assert results["figures"]["not_completed"]["change"] == SPREAD
    assert results["figures"]["outcomes"]["cannot_reach"]["clear"] is True
    assert results["segments"][0]["id"] == 1000
    assert results["segments"][0]["vehicles_after"] == 150


def test_results_of_earlier_settings_are_marked(api: TestClient, database: Settings) -> None:
    number = create(api)["scenario"]["id"]
    finish(database, number)
    execute(database, "UPDATE simulation.scenarios SET version = 'v0'")
    assert api.get(f"{BASE}/scenarios/{number}").json()["scenario"]["outdated"] is True
    assert create(api)["reused"] is False


def test_a_waiting_scenario_is_cancelled_at_once(api: TestClient) -> None:
    number = create(api)["scenario"]["id"]
    assert api.post(f"{BASE}/scenarios/{number}/cancel").json()["state"] == "cancelled"
    response = api.post(f"{BASE}/scenarios/{number}/cancel")
    assert response.status_code == 409


def test_a_running_scenario_is_stopped_by_the_worker(
    api: TestClient, database: Settings, queue: MemoryQueue
) -> None:
    number = create(api)["scenario"]["id"]
    execute(database, "UPDATE simulation.scenarios SET state = 'running'")
    scenario = api.post(f"{BASE}/scenarios/{number}/cancel").json()
    assert (scenario["state"], scenario["cancel_requested"]) == ("running", True)
    # Nobody else would end it if the worker has disappeared.
    queue.values.clear()
    assert api.post(f"{BASE}/scenarios/{number}/cancel").json()["state"] == "cancelled"


def test_unknown_scenarios_are_reported(api: TestClient) -> None:
    number = "00000000-0000-0000-0000-000000000000"
    assert api.get(f"{BASE}/scenarios/{number}").status_code == 404
    assert api.post(f"{BASE}/scenarios/{number}/cancel").status_code == 404


def test_a_missing_setup_is_reported(database: Settings, queue: MemoryQueue) -> None:
    settings = database.model_copy(update={"city_name": "Elsewhere"})
    with TestClient(create_app(settings)) as client:
        response = client.get(f"{BASE}/info")
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "The Digital Twin has not been set up"


def test_the_page_may_send_changes(client: TestClient) -> None:
    response = client.options(
        f"{BASE}/scenarios",
        headers={
            "Origin": "http://frontend.test",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
