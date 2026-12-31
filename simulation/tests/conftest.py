"""A small town with a ring, which real SUMO programs convert and simulate in seconds."""

import json
import math
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from data_pipeline.config import DatabaseSettings, NetworkPaths
from data_pipeline.network.graph import get_degree_lengths
from data_pipeline.storage.postgres import create_database_engine
from simulation.assumptions import Assumptions, read_assumptions
from simulation.config import SimulationPaths
from simulation.matching import Matcher, read_network
from simulation.network import (
    OsmWriter,
    Restriction,
    RoadPoint,
    StudyArea,
    StudySegment,
    convert,
    write_types,
)
from simulation.roadside import Place
from simulation.stages import RING_NAME, Workflow

LONGITUDE, LATITUDE = 76.0, 10.0
EAST, NORTH = get_degree_lengths(LATITUDE)
RING_M, INNER_M, OUTER_M = 60, 250, 600
SHA256 = "test-extract"

# Numbers of the junctions, by direction from the centre: north, east, south, west
RING = (10, 20, 30, 40)
INNER = (110, 120, 130, 140)
OUTER = (210, 220, 230, 240)
GATED_STREET = 5000
RESTRICTED = (3000, 5003)  # From the northern road into the north-western street


def place(east: float, north: float) -> tuple[float, float]:
    return LONGITUDE + east / EAST, LATITUDE + north / NORTH


def at(degrees: float, distance: float) -> tuple[float, float]:
    """A place seen from the centre. Degrees run clockwise from north."""
    angle = math.radians(degrees)
    return place(distance * math.sin(angle), distance * math.cos(angle))


def create_segment(
    number: int, start: int, end: int, points: list[tuple[float, float]], **values: Any
) -> StudySegment:
    length = sum(
        math.hypot((b[0] - a[0]) * EAST, (b[1] - a[1]) * NORTH)
        for a, b in zip(points, points[1:], strict=False)
    )
    standard = {
        "name": None,
        "road_class": "primary",
        "oneway": False,
        "roundabout": False,
        "lanes": 2,
        "lanes_assumed": False,
        "speed_kmh": 40.0,
        "level": 0,
    }
    return StudySegment(
        id=number,
        osm_way_id=number // 1000,
        start=start,
        end=end,
        length_m=length,
        points=tuple(points),
        **standard | values,
    )


def create_study(clockwise: bool = True) -> StudyArea:
    segments = []
    for index in range(4):
        angle, following = 90 * index, (index + 1) % 4
        curve = [at(angle + step, RING_M) for step in range(0, 91, 15)]
        ends = (RING[index], RING[following])
        segments.append(
            create_segment(
                1000 + index,
                *(ends if clockwise else ends[::-1]),
                curve if clockwise else curve[::-1],
                name=RING_NAME,
                oneway=True,
                roundabout=True,
            )
        )
        segments.append(
            create_segment(
                2000 + index,
                RING[index],
                INNER[index],
                [at(angle, RING_M), at(angle, INNER_M)],
                name="Main Road",
            )
        )
        # Each outer road is a way of its own, so restrictions can name it.
        segments.append(
            create_segment(
                3000 + 1000 * (index > 0) + index,
                INNER[index],
                OUTER[index],
                [at(angle, INNER_M), at(angle, OUTER_M)],
                name="Main Road",
            )
        )
        corners = [at(angle, INNER_M), at(angle + 45, 200), at(angle + 90, INNER_M)]
        segments.append(
            create_segment(
                5000 + index,
                INNER[index],
                INNER[following],
                corners,
                road_class="residential",
                lanes=1,
                lanes_assumed=True,
            )
        )
    gate = next(s for s in segments if s.id == GATED_STREET).points[1]
    return StudyArea(
        segments=sorted(segments, key=lambda segment: segment.id),
        points=[
            RoadPoint("gate", "closed", None, GATED_STREET, gate),
            RoadPoint("traffic_signals", None, INNER[1], None, at(90, INNER_M)),
        ],
        restrictions=[Restriction(1, "no_right_turn", INNER[0], 3, 5)],
        gateways=frozenset(OUTER),
    )


def create_places() -> list[Place]:
    """A crossing and bus stops beside the eastern road and one far from any road."""
    return [
        Place("node/1", "crossing", None, at(90, 420)),
        Place("node/2", "bus_stop", "East, outbound", place(400, 6)),
        Place("node/3", "bus_stop", "East, inbound", place(480, -6)),
        Place("node/4", "bus_stop", "Far away", place(300, 300)),
    ]


def change(assumptions: Assumptions, **values: Any) -> Assumptions:
    """Replace values, with `__` for the dot in a key."""
    entries = dict(assumptions.entries)
    for name, value in values.items():
        key = name.replace("__", ".")
        entries[key] = replace(entries[key], value=value)
    return Assumptions(entries)


@pytest.fixture(scope="session")
def assumptions() -> Assumptions:
    """The real assumptions with little traffic in a small area."""
    return change(
        read_assumptions(),
        study_area={"longitude": LONGITUDE, "latitude": LATITUDE, "radius_m": 700},
        demand__daily_trips=1200,
        demand__shortest_trip_m=100,
        runs__seeds=[1, 2],
        runs__test_car_minutes=60,
        results__few_vehicles=1,
    )


@pytest.fixture(scope="session")
def make_matcher(
    tmp_path_factory: pytest.TempPathFactory, assumptions: Assumptions
) -> Callable[[StudyArea], Matcher]:
    def make(study: StudyArea) -> Matcher:
        paths = SimulationPaths(tmp_path_factory.mktemp("network"))
        writer = OsmWriter(study)
        writer.write(paths.osm)
        width = assumptions["network.lane_width_m"]
        write_types(paths.types, assumptions["demand.heavy_vehicle_classes"], width)
        convert(paths.osm, paths.types, paths.net, writer.gate_ends)
        return Matcher(study, read_network(paths.net))

    return make


@pytest.fixture(scope="session")
def matcher(make_matcher: Callable[[StudyArea], Matcher]) -> Matcher:
    return make_matcher(create_study())


@pytest.fixture(scope="session")
def workflow(tmp_path_factory: pytest.TempPathFactory, assumptions: Assumptions) -> Workflow:
    """A finished simulation of two seeds."""
    root = tmp_path_factory.mktemp("workflow")
    network_paths = NetworkPaths(root / "roads")
    network_paths.results.parent.mkdir(parents=True, exist_ok=True)
    extract = {"sha256": SHA256, "data_date": "2026-01-02T00:00:00+00:00"}
    network_paths.results.write_text(json.dumps({"extract": extract}), encoding="utf-8")
    workflow = Workflow(SimulationPaths(root / "simulation"), network_paths, assumptions)
    workflow.stored_study, workflow.places = create_study(), create_places()
    workflow.network()
    workflow.simulate()
    workflow.summarise()
    return workflow


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A temporary database, so that the tests never touch the real one."""
    settings = DatabaseSettings()
    name = f"cityflow_test_{uuid4().hex}"
    server = create_database_engine(settings).execution_options(
        isolation_level="AUTOCOMMIT"
    )
    try:
        with server.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
    except OperationalError:
        pytest.skip("PostgreSQL is not running")
    engine = create_database_engine(settings.model_copy(update={"postgres_db": name}))
    yield engine
    engine.dispose()
    with server.connect() as connection:
        connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    server.dispose()
