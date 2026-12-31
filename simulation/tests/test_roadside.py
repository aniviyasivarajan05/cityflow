import json
from pathlib import Path

import httpx2
import numpy as np
import pandas as pd
import pytest

from conftest import RING, change, create_places, create_study
from data_pipeline.config import NetworkSettings
from simulation.assumptions import Assumptions
from simulation.demand import write_trips
from simulation.matching import Matcher
from simulation.network import OsmWriter, insert_points, list_missing_connections
from simulation.roadside import (
    add_stops,
    download_places,
    find_bus_stops,
    find_crossings,
    read_places,
    write_crossings,
)
from simulation.stages import RING_NAME, Workflow

EASTERN_ROAD = 4001
AREA = {"longitude": 76.0, "latitude": 10.0, "radius_m": 700}
ANSWER = {
    "osm3s": {"timestamp_osm_base": "2026-01-02T00:00:00Z"},
    "elements": [
        {"type": "node", "id": 5, "lat": 10.0, "lon": 76.0, "tags": {"highway": "bus_stop"}},
        {
            "type": "way",
            "id": 6,
            "center": {"lat": 10.1, "lon": 76.1},
            "tags": {"footway": "crossing", "name": "Zebra"},
        },
    ],
}


def test_places_are_requested_once(tmp_path: Path) -> None:
    requests = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=ANSWER)

    path, details = tmp_path / "places.json", tmp_path / "details.json"
    for _ in range(2):
        client = httpx2.Client(transport=httpx2.MockTransport(answer))
        saved = download_places(NetworkSettings(), path, details, AREA, client)
    assert len(requests) == 1
    assert saved.data_date.startswith("2026-01-02")
    assert "@" not in requests[0].headers["User-Agent"]
    places = {place.id: place for place in read_places(path)}
    assert places["node/5"].kind == "bus_stop"
    assert places["way/6"].location == (76.1, 10.1)

    path.write_text(json.dumps(ANSWER | {"elements": []}), encoding="utf-8")
    client = httpx2.Client(transport=httpx2.MockTransport(answer))
    download_places(NetworkSettings(), path, details, AREA, client)
    assert len(requests) == 2


def test_crossings_are_mapped_or_assumed_on_named_streets(assumptions: Assumptions) -> None:
    crossings, counts = find_crossings(create_study(), create_places(), assumptions)
    mapped = [c for c in crossings if c.mapped]
    assert [c.segment for c in mapped] == [EASTERN_ROAD]
    assert mapped[0].position_m == pytest.approx(170, abs=1)
    study = {segment.id: segment for segment in create_study().segments}
    assumed = {study[c.segment].name for c in crossings if not c.mapped}
    assert assumed == {RING_NAME}
    assert counts["mapped"] == 1
    none = change(assumptions, roadside__crossing_groups_per_hour=0)
    assert find_crossings(create_study(), create_places(), none) == ([], {})


def test_points_are_added_along_a_line() -> None:
    line = ((76.0, 10.0), (76.001, 10.0), (76.002, 10.0))
    places, added = insert_points(line, [150.0, 20.0])
    assert len(places) == 5
    assert [round(position) for position in added.values()] == [20, 150]
    assert list(added) == [1, 3]
    assert places == sorted(places)


def test_bus_stops_serve_the_lane_on_their_side(
    matcher: Matcher, assumptions: Assumptions
) -> None:
    stops, counts = find_bus_stops(matcher, create_places(), assumptions)
    # Traffic keeps left, so the stop north of the road serves traffic to the east.
    assert set(stops) == {"40010", "-40010"}
    assert counts == {"used": 2, "no_clear_road": 1}
    for edge, positions in stops.items():
        assert 0 < positions[0] < matcher.network.edges[edge].length_m


def test_stops_leave_the_demand_unchanged(workflow: Workflow, tmp_path: Path) -> None:
    from simulation.demand import generate_trips

    busy = change(workflow.assumptions, demand__daily_trips=20_000)
    plain = generate_trips(workflow.terminals, busy, 3)
    stops = workflow.roadside["bus_stops"]
    trips = add_stops(plain, workflow.matcher, stops, busy, 3)
    pd.testing.assert_frame_equal(trips[plain.columns], plain)
    pd.testing.assert_frame_equal(trips, add_stops(plain, workflow.matcher, stops, busy, 3))

    buses = trips[trips["vehicle"] == "bus"]
    assert buses["calls"].map(len).sum() > 0
    assert trips.loc[trips["vehicle"] != "bus", "calls"].map(len).sum() == 0
    assert {call.edge for calls in buses["calls"] for call in calls} <= set(stops)
    leaving = trips[trips["first_stop"].notna()]
    assert set(leaving["kind"]) <= {"outbound", "internal"}
    assert all(row.first_stop.edge == row.origin for row in leaving.itertuples())
    autos = leaving.loc[leaving["vehicle"] == "autorickshaw", "first_stop"]
    assert np.mean([stop.seconds for stop in autos]) == pytest.approx(20, rel=0.3)

    write_trips(trips.head(200), busy, tmp_path / "trips.xml")
    text = (tmp_path / "trips.xml").read_text(encoding="utf-8")
    assert text.count("<trip ") == 200
    assert text.count("<stop ") > 0


def test_people_cross_more_often_in_busy_hours(
    assumptions: Assumptions, tmp_path: Path
) -> None:
    path = tmp_path / "people.xml"
    signals = {"-1": (3, 9.0, True)}
    groups = write_crossings(path, signals, assumptions, 1)
    rate = assumptions["roadside.crossing_groups_per_hour"]
    shares = np.array(assumptions["demand.hourly_shares"])
    # The next group waits until the previous one has crossed, so there are fewer.
    assert 0.5 * rate * (shares / shares.max()).sum() < groups
    assert groups < 1.1 * rate * (shares / shares.max()).sum()
    text = path.read_text(encoding="utf-8")
    durations = [float(part.split('"')[1]) for part in text.split("<phase ")[1:]]
    assert sum(durations) == 86400
    assert 'state="rrr"' in text
    assert write_crossings(path, signals, assumptions, 1) == groups
    assert path.read_text(encoding="utf-8") == text
    assert write_crossings(path, signals, assumptions, None) == 0
    assert 'state="r' not in path.read_text(encoding="utf-8")


def test_parked_vehicles_and_slow_streets_change_the_roads(tmp_path: Path) -> None:
    writer = OsmWriter(create_study(), {}, [RING_NAME], {RING_NAME: 0.5})
    writer.write(tmp_path / "area.osm.xml")
    text = (tmp_path / "area.osm.xml").read_text(encoding="utf-8")
    ring = text[text.index('<way id="10000">') :].split("</way>")[0]
    assert 'k="lanes" v="1"' in ring
    assert 'k="maxspeed" v="20"' in ring
    road = text[text.index('<way id="20000">') :].split("</way>")[0]
    assert 'k="lanes" v="2"' in road
    assert 'k="maxspeed" v="40"' in road


def test_short_roads_open_every_lane_to_every_exit(tmp_path: Path) -> None:
    path = tmp_path / "net.xml"

    def write(length: float) -> None:
        lanes = "".join(f'<lane id="a_{i}" length="{length}"/>' for i in range(2))
        path.write_text(
            f'<net><edge id="a">{lanes}</edge><edge id="b"><lane id="b_0" length="50"/>'
            '<lane id="b_1" length="50"/></edge><connection from="a" to="b" fromLane="0" '
            'toLane="0" disallow="bus"/></net>',
            encoding="utf-8",
        )

    write(8)
    assert list_missing_connections(path, 30) == [
        '<connection from="a" to="b" fromLane="1" toLane="1" disallow="bus"/>'
    ]
    assert list_missing_connections(path, 0) == []
    write(80)
    assert list_missing_connections(path, 30) == []


def test_crossings_keep_the_ring_closed(workflow: Workflow) -> None:
    assert len(workflow.ring) >= len(RING)
    assert workflow.signals
    crossings = workflow.roadside["crossings"]
    assert {row["mapped"] for row in crossings} == {True, False}
