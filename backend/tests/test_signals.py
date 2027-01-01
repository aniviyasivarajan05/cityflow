import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from database import create_test_database
from test_network import CITY
from test_simulation import SHA256
from test_simulation import fill as fill_simulation

BASE = "/api/v1/signals"
RULE = {"key": "amber_s", "label": "Amber", "value": 3, "unit": "seconds", "source": "IRC:93"}
CASE = {
    "key": "evening",
    "label": "Evening peak",
    "description": "Standard demand",
    "start_minute": 1020,
    "end_minute": 1080,
}
DETAILS = {
    "inventory": {
        "signals": [
            {
                "signal": "1",
                "kind": kind,
                "mapped_points": int(kind == "mapped"),
                "longitude": 76.2,
                "latitude": 10.5,
                "roads": ["M.G. Road"],
            }
            for kind in ("mapped", "guessed")
        ],
        "crossings": 78,
        "mapped_crossings": 22,
    },
    "rules": [RULE],
    "design": [RULE | {"key": "units", "value": {"car": 1.0}}],
    "cases": [CASE],
    "tuning_seeds": [101],
    "comparison_seeds": [111, 112],
    "need_detectors": ["default", "actuated", "max_pressure"],
    "tuning": {
        "chosen": {"gap_s": 3},
        "tested": [{"name": "gap_s", "value": 3, "travel_s": [300.1]}],
        "volumes": {},
    },
    "minutes": {"tuning": 10.04, "comparison": 50},
    "runs": {"count": 10, "average_seconds": 170},
}
APPROACH = {
    "approach": "a",
    "name": "M.G. Road",
    "side": "north",
    "lanes": 1,
    "crossing_m": 7.0,
    "phases": [0],
    "segment_id": 1000,
    "peak_vehicles": 500,
}
TIMING = {
    "kind": "fixed",
    "shortest": [13, 13],
    "longest": [60, 60],
    "green": [15, 20],
    "cycle": 45,
    "flow_ratios": [0.2, 0.3],
    "calculated_cycle": 44.1,
    "gap": None,
    "decision": None,
    "turn_shares": {},
    "saturation": {},
}
GREENS = {
    "phases": [{"mean": 15, "shortest": 15, "longest": 15, "count": 80}] * 2,
    "example": [[0, 3, 15], [1, 23, 20]],
}


def create_difference(before: float, after: float, clear: bool = True) -> dict[str, Any]:
    return {
        "before": {"mean": before, "sd": 1.0},
        "after": {"mean": after, "sd": 1.0},
        "change": {"mean": after - before, "sd": 0.5},
        "clear": clear,
        "seeds": 5,
    }


FIGURES = {
    name: create_difference(300, 290)
    for name in (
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
} | {
    "outcomes": {},
    "problems": {
        name: create_difference(1, 1, False)
        for name in ("teleported", "overlaps", "gridlock_minutes")
    },
}
AREA = {
    "area": {
        "figures": FIGURES,
        "gained": [1000, 999],
        "lost": [],
        "longer_queues": [
            {
                "junction_id": 10,
                "roads": ["M.G. Road"],
                "longitude": 76.2,
                "latitude": 10.5,
                **create_difference(1, 9),
            }
        ],
    },
    "seeds": [{"seed": 111, "travel_before_s": 300, "travel_after_s": 290}],
    "against": {"actuated": create_difference(295, 290, False)},
}
APPROACH_RESULTS = {
    name: create_difference(20, 10)
    for name in ("wait_s", "longest_wait_s", "queue", "longest_queue", "stops", "vehicles")
}


async def fill(connection: asyncpg.Connection) -> None:
    """One mapped and one hypothetical signal. Only the mapped one has results."""
    await fill_simulation(connection)
    network = await connection.fetchval("SELECT id FROM network.networks")
    study = await connection.fetchval(
        "INSERT INTO simulation.signal_studies (network_id, network_sha256, "
        "simulation_version, version, content_sha256, program, generated_at, details) "
        "VALUES ($1, $2, 'v1', 's1', 'c', 'Eclipse SUMO 1', $3, $4) RETURNING id",
        network,
        SHA256,
        datetime(2026, 1, 2, tzinfo=UTC),
        json.dumps(DETAILS),
    )
    for position, kind in enumerate(("mapped", "hypothetical")):
        await connection.execute(
            "INSERT INTO simulation.signal_junctions VALUES ($1, $2, $3, 'Place', $2, 'Busy', "
            "ST_SetSRID(ST_MakePoint(76.2, 10.5), 4326), 2, $4)",
            study,
            kind,
            position,
            json.dumps([APPROACH]),
        )
        for plan in ("max_pressure", "fixed"):
            await connection.execute(
                "INSERT INTO simulation.signal_plans VALUES ($1, $2, 'evening', $3, $4, $5)",
                study,
                kind,
                plan,
                json.dumps(TIMING | {"kind": plan}),
                json.dumps(GREENS),
            )
    for plan, verdict in (("max_pressure", "not_clear"), ("fixed", "better")):
        await connection.execute(
            "INSERT INTO simulation.signal_area_results "
            "VALUES ($1, 'evening', 'mapped', $2, $3, $4)",
            study,
            plan,
            verdict,
            json.dumps(AREA),
        )
        await connection.execute(
            "INSERT INTO simulation.signal_approach_results "
            "VALUES ($1, 'evening', $2, 'mapped', 'a', $3)",
            study,
            plan,
            json.dumps(APPROACH_RESULTS),
        )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings.model_copy(update={"city_name": CITY})


@pytest.fixture
def api(database: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as client:
        yield client


def get(api: TestClient, path: str) -> Any:
    response = api.get(BASE + path)
    assert response.status_code == 200, response.text
    return response.json()


def execute(database: Settings, statement: str, *values: object) -> None:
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


def test_overview_separates_the_kinds_of_signals(api: TestClient) -> None:
    overview = get(api, "/overview")
    assert overview["kind"] == "simulated"
    assert not overview["outdated"]
    assert [row["kind"] for row in overview["inventory"]["signals"]] == ["mapped", "guessed"]
    assert [row["kind"] for row in overview["junctions"]] == ["mapped", "hypothetical"]
    assert overview["junctions"][0]["approaches"] == [APPROACH]
    assert (overview["cases"][0]["start"], overview["cases"][0]["end"]) == ("17:00", "18:00")
    assert not set(overview["tuning_seeds"]) & set(overview["comparison_seeds"])
    assert overview["rules"] == [RULE]
    assert overview["simulation_minutes"] == 60


def test_comparison_holds_plans_approaches_and_the_area(api: TestClient) -> None:
    comparison = get(api, "/comparison?case=evening&scope=mapped")
    assert [plan["plan"] for plan in comparison["plans"]] == ["fixed", "max_pressure"]
    fixed, pressure = comparison["plans"]
    assert (fixed["verdict"], pressure["verdict"]) == ("better", "not_clear")
    assert fixed["area"]["travel_with_unfinished_s"]["change"] == {"mean": -10, "sd": 0.5}
    assert fixed["area"]["teleported"]["clear"] is False
    assert fixed["approaches"][0]["wait_s"]["after"]["mean"] == 10
    assert fixed["longer_queues"][0]["clear"] is True
    # The second road is no longer part of the network.
    assert fixed["gained"] == [{"id": 1000, "name": "M.G. Road"}, {"id": 999, "name": None}]
    timing = comparison["timings"][0]
    assert (timing["junction"], timing["plan"], timing["green"]) == ("mapped", "fixed", [15, 20])
    assert timing["example"] == [[0, 3, 15], [1, 23, 20]]


def test_group_without_results_is_empty(api: TestClient) -> None:
    comparison = get(api, "/comparison?case=evening&scope=hypothetical")
    assert comparison["plans"] == []
    assert {timing["junction"] for timing in comparison["timings"]} == {"hypothetical"}


@pytest.mark.parametrize(
    "query",
    ["", "case=evening", "case=evening&scope=guessed", "case=Evening!&scope=mapped"],
)
def test_wrong_parameters_are_refused(api: TestClient, query: str) -> None:
    response = api.get(f"{BASE}/comparison?{query}")
    assert response.status_code == 422
    assert response.json()["error"]["message"]


def test_the_valid_cases_are_named(api: TestClient) -> None:
    response = api.get(f"{BASE}/comparison?case=night&scope=mapped")
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "The case must be one of: evening"


@pytest.mark.parametrize(
    ("change", "undo"),
    [
        (
            "UPDATE network.networks SET sha256 = 'other'",
            f"UPDATE network.networks SET sha256 = '{SHA256}'",
        ),
        (
            "UPDATE simulation.runs SET version = 'v2'",
            "UPDATE simulation.runs SET version = 'v1'",
        ),
    ],
)
def test_results_are_outdated_after_a_change(
    api: TestClient, database: Settings, change: str, undo: str
) -> None:
    execute(database, change)
    try:
        assert get(api, "/overview")["outdated"]
        assert get(api, "/comparison?case=evening&scope=mapped")["outdated"]
    finally:
        execute(database, undo)
    assert not get(api, "/overview")["outdated"]


@pytest.mark.parametrize("path", ["/overview", "/comparison?case=evening&scope=mapped"])
def test_says_when_nothing_is_stored(database: Settings, path: str) -> None:
    other = database.model_copy(update={"city_name": "Elsewhere"})
    with TestClient(create_app(other)) as client:
        response = client.get(BASE + path)
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "The comparison of signals has not been loaded"


def test_the_api_cannot_start_or_change_anything(api: TestClient) -> None:
    for path in ("/overview", "/comparison"):
        assert api.post(BASE + path).status_code == 405
