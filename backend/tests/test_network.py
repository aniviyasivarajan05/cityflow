import asyncio
import gzip
import json
import math
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.main import create_app
from database import create_test_database, read_migrations

BASE = "/api/v1/network"
CITY = "Testville"
LONGITUDE, LATITUDE = 76.2, 10.5
DATA_DATE = datetime(2026, 1, 2, tzinfo=UTC)
REQUESTS = ["/summary", "/roads?query=round", "/segments/1000", "/junctions", "/tiles/0/0/0.mvt"]

SHARE = {"mapped_segments": 1, "mapped_share": 0.5, "mapped_length_share": 0.25}
RESULTS = {
    "junctions": 1,
    "dead_ends": 3,
    "connectors": 0,
    "boundary_points": 0,
    "segments": 3,
    "length_km": 0.6,
    "oneway_length_km": 0.2,
    "bridges": 0,
    "classes": [
        {
            "road_class": "primary",
            "road_group": "primary",
            "segments": 2,
            "length_km": 0.4,
            "assumed_speed_kmh": 50,
            "mapped_speed_segments": 2,
        }
    ],
    "sources": dict.fromkeys(("name", "oneway", "lanes", "speed", "bridge"), SHARE),
    "routing": {"junctions": 3, "segments": 2, "length_km": 0.4},
    "excluded": {
        "segments": 1,
        "length_km": 0.2,
        "junctions": 1,
        "separate_parts": 0,
        "reasons": {"one_direction_only": {"segments": 1, "length_km": 0.2}},
        "roads_left_out": {"mapped as an area": {"roads": 1, "length_km": 0.1}},
    },
    "importance": {"places": 4, "spacing_m": 500},
    "findings": [],
}


async def create_tables(connection: asyncpg.Connection) -> None:
    for statement in read_migrations():
        await connection.execute(statement)


async def fill(connection: asyncpg.Connection) -> None:
    """A main road in two segments and a local one-way road without a name."""
    await create_tables(connection)
    network = await connection.fetchval(
        "INSERT INTO network.networks (city, centre, radius_km, source, data_date, "
        "downloaded_at, sha256, results) VALUES ($1, ST_SetSRID(ST_MakePoint($2, $3), "
        "4326), 2, $4, $5, $5, $6, $7) RETURNING id",
        CITY,
        LONGITUDE,
        LATITUDE,
        json.dumps(
            {
                "name": "OpenStreetMap",
                "url": "https://osm.test",
                "licence": "ODbL 1.0",
                "licence_url": "https://licence.test",
                "attribution": "© OpenStreetMap contributors",
            }
        ),
        DATA_DATE,
        "abcdef0123456789",
        json.dumps(RESULTS),
    )
    places = {10: (0, 0), 20: (-0.002, 0), 30: (0.002, 0), 40: (0, 0.002)}
    for number, (east, north) in places.items():
        main = number == 10
        await connection.execute(
            "INSERT INTO network.junctions VALUES ($1, $2, $3, $4, $5, $6, $7, true, $8, "
            "$9, ST_SetSRID(ST_MakePoint($10, $11), 4326))",
            network,
            number,
            number // 10,
            "junction" if main else "dead_end",
            3 if main else 1,
            "Test Junction" if main else None,
            json.dumps(["M.G. Road"]),
            0.123456789 if main else 0.0,
            1 if main else None,
            LONGITUDE + east,
            LATITUDE + north,
        )
    roads = (
        (1000, 20, 10, "primary", "M.G. Road", "NH 1", False, 300.0),
        (1001, 10, 30, "primary", "M.G. Road", "NH 1", False, 100.0),
        (2000, 10, 40, "local", None, None, True, 200.0),
    )
    for number, start, end, group, name, ref, oneway, length in roads:
        await connection.execute(
            "INSERT INTO network.segments VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, "
            "$11, false, 2, true, 36, $12, false, true, false, false, 0, $13, $14, "
            "ST_MakeLine((SELECT location FROM network.junctions WHERE id = $4), "
            "(SELECT location FROM network.junctions WHERE id = $5)))",
            network,
            number,
            number // 1000,
            start,
            end,
            "primary" if group == "primary" else "residential",
            group,
            name,
            ref,
            "mgroad mahatmagandhiroad nh1" if name else "",
            oneway,
            name is None,
            length,
            not oneway,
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


def get(api: TestClient, path: str, **params: Any) -> Any:
    response = api.get(f"{BASE}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def get_message(response: Any, status: int) -> str:
    assert response.status_code == status, response.text
    return response.json()["error"]["message"]


def get_tile_path(zoom: int, longitude: float = LONGITUDE) -> str:
    size = 2**zoom
    y = (1 - math.asinh(math.tan(math.radians(LATITUDE))) / math.pi) / 2 * size
    return f"{BASE}/tiles/{zoom}/{int((longitude + 180) / 360 * size)}/{int(y)}.mvt"


def test_summary_states_size_source_and_date(api: TestClient) -> None:
    summary = get(api, "/summary")

    assert (summary["city"], summary["radius_km"]) == (CITY, 2)
    assert summary["centre"] == {"latitude": LATITUDE, "longitude": LONGITUDE}
    assert (summary["junctions"], summary["segments"], summary["length_km"]) == (1, 3, 0.6)
    assert summary["source"]["attribution"] == "© OpenStreetMap contributors"
    assert summary["data_date"] == "2026-01-02T00:00:00Z"
    assert summary["version"].startswith("abcdef012345-")
    assert summary["sources"]["speed"]["mapped_length_share"] == 0.25
    assert summary["importance_spacing_m"] == 500


def test_corrected_lanes_of_the_simulation_are_shown(
    api: TestClient, database: Settings
) -> None:
    async def run(statement: str, *values: Any) -> None:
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

    adjusted = {"lanes": [{"osm_way_id": 1, "corrected": 1}]}
    add = (
        "INSERT INTO simulation.runs (network_id, network_sha256, version, program, "
        "start_minute, end_minute, interval_minutes, few_vehicles, assumptions, results) "
        "SELECT id, sha256, 'v1', 'SUMO', 360, 390, 15, 5, '[]', $1 FROM network.networks"
    )
    asyncio.run(run(add, json.dumps({"network": {"adjusted": adjusted}})))
    try:
        segment = get(api, "/segments/1000")
        assert segment["lanes"] == {"value": 1, "source": "corrected"}
        assert segment["mapped_lanes"] == 2
        other = get(api, "/segments/2000")
        assert (other["lanes"]["source"], other["mapped_lanes"]) == ("assumed", None)
    finally:
        asyncio.run(run("DELETE FROM simulation.runs"))


def test_segment_separates_mapped_and_assumed_values(api: TestClient) -> None:
    segment = get(api, "/segments/1000")

    assert (segment["name"], segment["ref"]) == ("M.G. Road", "NH 1")
    assert segment["speed_kmh"] == {"value": 36, "source": "mapped"}
    assert segment["lanes"] == {"value": 2, "source": "assumed"}
    assert segment["mapped_lanes"] is None
    assert segment["bridge"] == {"value": False, "source": "assumed"}
    assert segment["free_flow_seconds"] == 30
    assert segment["osm_url"] == "https://www.openstreetmap.org/way/1"
    assert (segment["start"]["kind"], segment["end"]["name"]) == ("dead_end", "Test Junction")
    assert segment["geometry"]["coordinates"][1] == [LONGITUDE, LATITUDE]


def test_one_way_segment_runs_from_start_to_end(api: TestClient) -> None:
    segment = get(api, "/segments/2000")

    assert segment["oneway"] == {"value": True, "source": "mapped"}
    assert segment["speed_kmh"]["source"] == "assumed"
    assert (segment["start"]["id"], segment["end"]["id"]) == (10, 40)
    assert not segment["routable"]


def test_unknown_segment_is_not_found(api: TestClient) -> None:
    assert get_message(api.get(f"{BASE}/segments/5"), 404) == "There is no road segment 5"


@pytest.mark.parametrize("query", ["mg road", "M.G.", "Gandhi", "nh 1"])
def test_search_ignores_spaces_and_punctuation(api: TestClient, query: str) -> None:
    [road] = get(api, "/roads", query=query)["roads"]

    assert (road["name"], road["refs"], road["segments"]) == ("M.G. Road", ["NH 1"], 2)
    assert road["length_km"] == pytest.approx(0.4)
    assert road["longest_segment_id"] == 1000
    assert road["bounds"]["west"] == pytest.approx(LONGITUDE - 0.002)
    assert road["middle"]["longitude"] == pytest.approx(LONGITUDE - 0.001)


@pytest.mark.parametrize("query", ["unknown", "..", "%%", "'; --"])
def test_search_without_a_match_is_empty(api: TestClient, query: str) -> None:
    assert get(api, "/roads", query=query)["roads"] == []


def test_junctions_give_their_share_of_routes(api: TestClient) -> None:
    result = get(api, "/junctions")

    [junction] = result["junctions"]
    assert result["places"] == 4
    assert (junction["rank"], junction["name"]) == (1, "Test Junction")
    assert junction["route_share"] == 0.123457


def test_tiles_hold_small_roads_only_from_zoom_12(api: TestClient) -> None:
    far, near = (api.get(get_tile_path(zoom)) for zoom in (11, 12))

    assert near.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    assert near.headers["cache-control"] == "public, max-age=3600"
    assert near.headers["content-encoding"] == "gzip"
    for tile in (far, near):
        assert b"roads" in tile.content
        assert b"M.G. Road" in tile.content
    assert b"residential" not in far.content
    assert b"residential" in near.content


def test_tile_is_compressed_only_when_accepted(api: TestClient) -> None:
    plain = api.get(get_tile_path(12), headers={"Accept-Encoding": "identity"})

    assert "content-encoding" not in plain.headers
    assert plain.content == api.get(get_tile_path(12)).content
    assert gzip.compress(plain.content) != plain.content


def test_tile_outside_the_network_is_empty(api: TestClient) -> None:
    response = api.get(get_tile_path(12, longitude=0))
    assert (response.status_code, response.content) == (200, b"")


@pytest.mark.parametrize(
    "path",
    [
        "/roads",
        "/roads?query=a",
        "/roads?query=road&limit=0",
        "/segments/0",
        "/segments/abc",
        "/segments/99999999999999999999",
        "/junctions?limit=21",
        "/tiles/17/0/0.mvt",
        "/tiles/1/2/0.mvt",
    ],
)
def test_invalid_parameters_are_rejected(client: TestClient, path: str) -> None:
    assert client.get(f"{BASE}{path}").status_code == 422


def test_repeated_request_is_served_from_the_cache(
    api: TestClient, cache: dict[str, tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = [get(api, path) for path in ("/summary", "/junctions")]
    assert len(cache) == 2
    monkeypatch.setattr("app.services.network.open_network", None)
    assert [get(api, path) for path in ("/summary", "/junctions")] == first


@pytest.mark.parametrize("path", REQUESTS)
def test_network_works_without_redis(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    for operation in ("read_cache", "write_cache"):
        monkeypatch.setattr(
            f"app.services.cache.{operation}",
            AsyncMock(side_effect=RedisConnectionError()),
        )

    assert api.get(f"{BASE}{path}").status_code == 200


async def leave_empty(connection: asyncpg.Connection) -> None:
    """A database to which the data pipeline has never written."""


@pytest.mark.parametrize("prepare", [leave_empty, create_tables])
def test_missing_network_is_reported(
    prepare: Any, cache: dict[str, tuple[str, int]]
) -> None:
    with create_test_database(prepare) as settings:
        with TestClient(create_app(settings)) as api:
            for path in REQUESTS:
                message = get_message(api.get(f"{BASE}{path}"), 503)
                assert message == "The road network has not been loaded"
    assert cache == {}


@pytest.mark.parametrize("path", REQUESTS)
def test_unavailable_database_is_reported(settings: Settings, path: str) -> None:
    offline = settings.model_copy(update={"postgres_port": 1})
    with TestClient(create_app(offline)) as api:
        message = get_message(api.get(f"{BASE}{path}"), 503)
    assert message == "Roads are temporarily unavailable"
