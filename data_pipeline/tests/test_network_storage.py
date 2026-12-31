import json
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import Engine, text

from data_pipeline.config import NetworkPaths, NetworkSettings
from data_pipeline.errors import PipelineError
from data_pipeline.network import stages
from data_pipeline.network.overpass import (
    LONGEST_WAIT_SECONDS,
    USER_AGENT,
    Extract,
    download_extract,
    load_extract,
)
from data_pipeline.storage.network import load_network
from road_map import LATITUDE, LONGITUDE, RoadMap, create_cross

Answer = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture
def paths(tmp_path: Path) -> NetworkPaths:
    return NetworkPaths(tmp_path)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> NetworkSettings:
    settings = NetworkSettings(
        _env_file=None,
        city_name="Testville",
        city_latitude=LATITUDE,
        city_longitude=LONGITUDE,
        network_radius_km=2,
        overpass_url="https://overpass.test/api",
    )
    monkeypatch.setattr(stages, "read_settings", lambda _: settings)
    return settings


class Overpass:
    """Gives the prepared answers in turn and keeps the requests."""

    def __init__(self, *answers: httpx2.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def download(
        self, settings: NetworkSettings, paths: NetworkPaths, refresh: bool = False
    ) -> Extract:
        client = httpx2.Client(transport=httpx2.MockTransport(self))
        return download_extract(settings, paths, refresh, client, self.waits.append)


def answer(roads: RoadMap, **extra: str) -> httpx2.Response:
    content = {"osm3s": {"timestamp_osm_base": "2026-01-02T03:04:05Z"}, **extra}
    return httpx2.Response(200, json=content | {"elements": roads.elements})


def create_roads() -> RoadMap:
    roads = create_cross()
    roads.road(10, [2, 1, 7, 3], highway="primary", name="M.G. Road")
    roads.point(6, 0, 50, barrier="gate", access="private")
    roads.point(7, 50, 0, highway="traffic_signals")
    roads.road(11, [4, 1, 6, 5])
    roads.restrict(20, "no_right_turn", 10, 1, 11)
    return roads


def test_extract_is_requested_once(settings: NetworkSettings, paths: NetworkPaths) -> None:
    server = Overpass(answer(create_roads()))
    first = server.download(settings, paths)
    second = server.download(settings, paths)

    assert first == second
    assert first.data_date == "2026-01-02T03:04:05+00:00"
    [request] = server.requests
    assert request.headers["User-Agent"] == USER_AGENT
    assert "around%3A2000%2C10.0%2C76.0" in request.content.decode()
    assert load_extract(paths)[1] == create_roads().elements


def test_new_radius_or_refresh_requests_again(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    server = Overpass(*(answer(create_roads()) for _ in range(3)))
    server.download(settings, paths)
    server.download(settings, paths, refresh=True)
    server.download(settings.model_copy(update={"network_radius_km": 3}), paths)
    assert len(server.requests) == 3


def test_failures_are_repeated_with_growing_waits(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    server = Overpass(
        httpx2.ConnectTimeout("slow"),
        answer(RoadMap(), remark="runtime error: Query timed out"),
        answer(create_roads()),
    )
    server.download(settings, paths)
    assert server.waits == [15, 30]


@pytest.mark.parametrize(("header", "wait"), [("40", 40), ("9999", LONGEST_WAIT_SECONDS)])
def test_requested_wait_is_respected_up_to_a_limit(
    settings: NetworkSettings, paths: NetworkPaths, header: str, wait: float
) -> None:
    busy = httpx2.Response(429, headers={"Retry-After": header})
    server = Overpass(busy, answer(create_roads()))
    server.download(settings, paths)
    assert server.waits == [wait]


def test_repeated_failure_keeps_the_saved_extract(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    Overpass(answer(create_roads())).download(settings, paths)
    server = Overpass(*(httpx2.Response(504) for _ in range(3)))
    with pytest.raises(PipelineError, match="after 3 attempts"):
        server.download(settings, paths, refresh=True)
    assert load_extract(paths)[0].data_date.startswith("2026-01-02")


def test_refused_request_is_not_repeated(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    server = Overpass(httpx2.Response(400))
    with pytest.raises(PipelineError, match="HTTP 400"):
        server.download(settings, paths)
    assert len(server.requests) == 1


def test_changed_extract_is_not_used(settings: NetworkSettings, paths: NetworkPaths) -> None:
    Overpass(answer(create_roads())).download(settings, paths)
    paths.extract.write_bytes(paths.extract.read_bytes() + b" ")
    with pytest.raises(PipelineError, match="no valid road extract"):
        load_extract(paths)


def build(roads: RoadMap, settings: NetworkSettings, paths: NetworkPaths) -> None:
    Overpass(answer(roads)).download(settings, paths, refresh=True)
    stages.run_build(paths)


def read_state(engine: Engine) -> list[list[tuple]]:
    queries = (
        "SELECT * FROM network.junctions ORDER BY id",
        "SELECT * FROM network.segments ORDER BY id",
        "SELECT * FROM network.road_points ORDER BY id",
        "SELECT * FROM network.turn_restrictions ORDER BY id",
        "SELECT id, city, radius_km, data_date, sha256, results FROM network.networks",
    )
    with engine.connect() as connection:
        return [[tuple(row) for row in connection.execute(text(q))] for q in queries]


def test_repeated_load_changes_nothing(
    settings: NetworkSettings, paths: NetworkPaths, engine: Engine
) -> None:
    build(create_roads(), settings, paths)
    first = load_network(paths, engine)
    state = read_state(engine)
    second = load_network(paths, engine)

    assert first == {
        "junctions": 5,
        "segments": 4,
        "road_points": 2,
        "turn_restrictions": 1,
        "changed_rows": 12,
    }
    assert second == first | {"changed_rows": 0}
    assert read_state(engine) == state


def test_load_follows_changes_of_the_roads(
    settings: NetworkSettings, paths: NetworkPaths, engine: Engine
) -> None:
    build(create_roads(), settings, paths)
    load_network(paths, engine)

    roads = create_cross()
    roads.road(10, [2, 1, 3], highway="primary", name="Mahatma Gandhi Road")
    build(roads, settings, paths)
    result = load_network(paths, engine)

    assert (result["road_points"], result["turn_restrictions"]) == (0, 0)
    # The crossing road is gone, so one undivided road is left.
    assert (result["junctions"], result["segments"]) == (2, 1)
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT name, ST_Length(path::geography), length_m FROM network.segments")
        ).all()
    [(name, measured, stored)] = rows
    assert name == "Mahatma Gandhi Road"
    assert stored == pytest.approx(measured, rel=1e-5)


def test_failed_load_keeps_the_previous_network(
    settings: NetworkSettings, paths: NetworkPaths, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(create_roads(), settings, paths)
    load_network(paths, engine)
    state = read_state(engine)

    monkeypatch.setattr("data_pipeline.network.graph.WGS84_AXIS_M", 6_000_000)
    roads = create_cross()
    roads.road(10, [2, 1, 3])
    build(roads, settings, paths)
    with pytest.raises(PipelineError, match="PostGIS measures"):
        load_network(paths, engine)
    assert read_state(engine) == state


def test_build_needs_an_extract_for_the_same_area(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    other = settings.model_copy(update={"network_radius_km": 3})
    Overpass(answer(create_roads())).download(other, paths)
    with pytest.raises(PipelineError, match="other settings"):
        stages.run_build(paths)


def test_report_states_source_and_licence(
    settings: NetworkSettings, paths: NetworkPaths
) -> None:
    build(create_roads(), settings, paths)
    stages.run_report(paths)
    report = paths.report.read_text(encoding="utf-8")

    assert "© OpenStreetMap contributors, ODbL 1.0" in report
    assert json.loads(paths.results.read_text(encoding="utf-8"))["extract"]["sha256"] in report
