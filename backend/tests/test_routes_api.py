"""Routes on the network of test_network, with a loop, a gate and a remote road added."""

import json
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.routing.search import SearchTimeoutError
from app.schemas.error import ErrorResponse
from database import create_test_database
from test_network import CITY, LATITUDE, LONGITUDE
from test_network import fill as fill_network

BASE = "/api/v1/routes"
# Places next to the roads, as degrees from the centre
WEST, EAST = (-0.0015, 0.0001), (0.0015, 0.0001)
NORTH, REMOTE = (0.0001, 0.0015), (0.0101, 0.0101)


async def fill(connection: asyncpg.Connection) -> None:
    await fill_network(connection)
    network = await connection.fetchval("SELECT id FROM network.networks")
    for number, east in ((50, 0.0100), (60, 0.0110)):
        await connection.execute(
            "INSERT INTO network.junctions SELECT $1, $2, $3, 'dead_end', 1, NULL, '[]', "
            "false, 0, NULL, ST_SetSRID(ST_MakePoint($4, $5), 4326)",
            network, number, number // 10, LONGITUDE + east, LATITUDE + 0.01,
        )
    roads = (
        # A detour south of the main road, and a road without a connection
        (3000, 20, 30, "Loop Road", 700.0, "0 0, 0 -0.002, 0.004 -0.002, 0.004 0"),
        (4000, 50, 60, "Remote Road", 110.0, "0 0, 0.001 0"),
    )
    for number, start, end, name, length, shape in roads:
        await connection.execute(
            "INSERT INTO network.segments SELECT network_id, $2, $3, $4, $5, 'residential', "
            "'local', $6, NULL, '', false, true, 2, true, 30, true, false, true, false, "
            "false, 0, $7, true, (SELECT ST_Translate(ST_GeomFromText($8, 4326), "
            "ST_X(location), ST_Y(location)) FROM network.junctions WHERE id = $4) "
            "FROM network.networks n, LATERAL (SELECT n.id AS network_id) i WHERE n.id = $1",
            network, number, number // 1000, start, end, name, length, f"LINESTRING({shape})",
        )
    # The turn restriction needs a road that is divided at the junction.
    await connection.execute("UPDATE network.segments SET osm_way_id = 9 WHERE id = 1001")
    await connection.execute(
        "INSERT INTO network.road_points VALUES ($1, 70, 7, 'gate', 'unclear', NULL, 3000, "
        "$2, ST_SetSRID(ST_MakePoint($3, $4), 4326))",
        network, json.dumps({"barrier": "gate"}), LONGITUDE, LATITUDE - 0.002,
    )
    await connection.execute(
        "INSERT INTO network.turn_restrictions VALUES "
        "($1, 1, 'no_left_turn', 10, 1, 2, NULL), ($1, 2, '', NULL, NULL, NULL, 'timed')",
        network,
    )


@pytest.fixture(scope="module")
def database() -> Iterator[Settings]:
    with create_test_database(fill) as settings:
        yield settings.model_copy(update={"city_name": CITY, "routing_snap_limit_m": 100})


@pytest.fixture(scope="module")
def api(database: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as client:
        yield client


def get_params(
    start: tuple[float, float], destination: tuple[float, float], **others: Any
) -> dict[str, Any]:
    return {
        "start_latitude": LATITUDE + start[1],
        "start_longitude": LONGITUDE + start[0],
        "destination_latitude": LATITUDE + destination[1],
        "destination_longitude": LONGITUDE + destination[0],
        **others,
    }


def plan(api: TestClient, *places: tuple[float, float], **others: Any) -> Any:
    response = api.get(BASE, params=get_params(*places, **others))
    assert response.status_code == 200, response.text
    return response.json()


def get_error(api: TestClient, status: int, *places: Any, **others: Any) -> str:
    response = api.get(BASE, params=get_params(*places, **others))
    assert response.status_code == status, response.text
    return ErrorResponse.model_validate(response.json()).error.message


def test_route_describes_itself(api: TestClient) -> None:
    result = plan(api, WEST, EAST)
    route = result["routes"][0]

    assert result["algorithm"] == "a_star"
    assert "without live traffic" in result["note"]
    # A quarter of road 1000 is left out, and as much of road 1001.
    assert route["distance_m"] == pytest.approx(300, abs=1)
    assert route["duration_s"] == pytest.approx(300 / 10 + route["junction_delay_s"], abs=0.2)
    assert route["assumed_speed_share"] == 0
    assert route["co2_g"] > 0
    assert route["road_names"] == ["M.G. Road"]
    assert route["segment_ids"] == [1000, 1001]
    assert [step["instruction"] for step in route["steps"]] == [
        "Head east on M.G. Road",
        "Arrive at the destination",
    ]
    line = route["geometry"]["coordinates"]
    assert line[0] == [pytest.approx(LONGITUDE + WEST[0]), pytest.approx(LATITUDE)]
    assert line[-1] == [pytest.approx(LONGITUDE + EAST[0]), pytest.approx(LATITUDE)]
    assert result["start"]["road"] == "M.G. Road"
    assert result["start"]["distance_m"] == pytest.approx(11, abs=0.2)
    assert result["original"] is None


def test_both_algorithms_give_the_same_route(api: TestClient) -> None:
    routes = [
        plan(api, WEST, EAST, algorithm=name)["routes"][0] for name in ("a_star", "dijkstra")
    ]
    assert routes[0] == routes[1]


def test_closure_applies_to_one_request_only(api: TestClient) -> None:
    usual = plan(api, WEST, EAST)
    changed = plan(api, WEST, (0.002, -0.001), closed=[1001])

    assert changed["closed_segments"] == [1001]
    assert changed["original"]["segment_ids"] == [1000, 1001, 3000]
    assert changed["routes"][0]["segment_ids"] == [1000, 3000]
    assert changed["routes"][0]["distance_m"] > changed["original"]["distance_m"]
    # The way round passes a gate whose access is not mapped.
    assert len(changed["routes"][0]["unclear_gates"]) == 1
    assert changed["routes"][0]["junction_delay_s"] >= 60
    assert plan(api, WEST, EAST) == usual


def test_turn_restriction_is_applied(api: TestClient) -> None:
    # Turning left from road 1 is forbidden, so the way leads round to come from the east.
    route = plan(api, WEST, NORTH)["routes"][0]
    assert route["segment_ids"] == [1000, 3000, 1001, 2000]


def test_clear_errors(api: TestClient) -> None:
    outside = get_error(api, 422, (0.1, 0), EAST)
    assert outside.startswith("The start is outside the road network, which reaches 2 km")
    far = get_error(api, 422, WEST, (0.005, 0.005))
    assert "m from the nearest road. Choose a place within 100 m of a road" in far
    assert "destination is on a closed road" in get_error(api, 422, WEST, EAST, closed=[1001])
    assert get_error(api, 422, WEST, EAST, closed=[5]) == "There is no road segment 5 to close"
    # The direct turn is forbidden, and the way round is closed.
    closed = get_error(api, 404, WEST, NORTH, closed=[3000])
    assert closed == "The closed roads leave no route to the destination"


def test_unreachable_places(api: TestClient) -> None:
    # The one-way road to the north ends without a way on.
    assert get_error(api, 404, NORTH, EAST).startswith("No route leads away from the start")
    assert get_error(api, 404, WEST, REMOTE).startswith("The destination cannot be reached")


@pytest.mark.parametrize(
    "others",
    [
        {"start_latitude": 91},
        {"start_latitude": "nan"},
        {"objective": "scenic"},
        {"alternatives": 3},
        {"closed": list(range(21))},
        {"closed": "x"},
    ],
)
def test_invalid_parameters(api: TestClient, others: dict[str, Any]) -> None:
    response = api.get(BASE, params={**get_params(WEST, EAST), **others})
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "Request validation failed"


def test_info_states_size_and_assumptions(api: TestClient) -> None:
    info = api.get(f"{BASE}/info").json()

    assert (info["city"], info["radius_km"], info["snap_limit_m"]) == (CITY, 2, 100)
    # Road 3000 is divided at the gate, and road 2000 has one direction only.
    assert info["graph"]["nodes"] == 7
    assert info["graph"]["arcs"] == 11
    assert info["gates"] == {"open": 0, "closed": 0, "unclear": 1}
    assert info["turn_restrictions"] == 1
    assert info["vehicle"]["source_licence"] == "Open Government Licence v3.0"


def test_time_limit(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def stop(*_: object, **__: object) -> None:
        raise SearchTimeoutError

    monkeypatch.setattr("app.services.route_planner.search", stop)
    assert get_error(api, 503, WEST, EAST) == "Planning the route took too long"


def test_routing_survives_an_unavailable_database(database: Settings) -> None:
    offline = database.model_copy(update={"postgres_port": 1})
    with TestClient(create_app(offline)) as client:
        assert get_error(client, 503, WEST, EAST) == "Roads are temporarily unavailable"
    with TestClient(create_app(database)) as client:
        usual = plan(client, WEST, EAST)
        planner = client.app.state.route_planner
        planner.settings = offline
        planner.checked_at = float("-inf")
        client.portal.call(planner.pool.close)
        assert plan(client, WEST, EAST) == usual


def test_missing_network(database: Settings) -> None:
    other = database.model_copy(update={"city_name": "Elsewhere"})
    with TestClient(create_app(other)) as client:
        assert "has not been loaded" in get_error(client, 503, WEST, EAST)
