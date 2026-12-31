import math

import pytest

from data_pipeline.network.attributes import (
    ASSUMED_SPEED_KMH,
    find_exclusion,
    parse_lanes,
    parse_speed,
    read_attributes,
    simplify_text,
)
from data_pipeline.network.overpass import ROAD_CLASSES
from road_map import AREA, RoadMap, create_cross, find_segments, get_kinds, get_points


def test_shared_point_joins_two_roads() -> None:
    roads = create_cross()
    roads.road(10, [2, 1, 3])
    roads.road(11, [4, 1, 5])
    network = roads.build()

    assert get_points(network, 10) == [(2, 1), (1, 3)]
    assert get_points(network, 11) == [(4, 1), (1, 5)]
    assert get_kinds(network) == {1: "junction", **dict.fromkeys((2, 3, 4, 5), "dead_end")}
    assert network.junctions[10].degree == 4
    assert all(s.length_m == pytest.approx(100, abs=0.01) for s in network.segments)


def test_bridge_does_not_join_the_road_below() -> None:
    roads = create_cross()
    roads.road(10, [2, 1, 3], bridge="yes", layer="1")
    roads.road(11, [4, 1, 5])
    network = roads.build()

    assert get_points(network, 10) == [(2, 3)]
    assert get_points(network, 11) == [(4, 5)]
    assert len(network.junctions) == 4
    assert sum(junction.routable for junction in network.junctions.values()) == 2


def test_bridge_joins_the_road_at_its_end() -> None:
    roads = create_cross()
    roads.road(10, [2, 1], bridge="yes", layer="1")
    roads.road(11, [1, 3])
    network = roads.build()

    assert get_points(network, 10) == [(2, 1)]
    assert get_points(network, 11) == [(1, 3)]
    assert all(segment.routable for segment in network.segments)
    assert [s.attributes.bridge for s in network.segments] == [True, False]


@pytest.mark.parametrize(
    ("value", "points"), [("yes", (2, 3)), ("-1", (3, 2)), ("no", (2, 3))]
)
def test_one_way_road_runs_in_the_direction_of_traffic(
    value: str, points: tuple[int, int]
) -> None:
    roads = create_cross()
    roads.road(10, [2, 1, 3], oneway=value)
    network = roads.build()
    [segment] = network.segments

    assert get_points(network, 10) == [points]
    assert segment.attributes.oneway is (value != "no")
    assert not segment.attributes.oneway_assumed
    # The shape follows the traffic as well.
    first = network.junctions[segment.start]
    assert segment.points[0] == (first.longitude, first.latitude)


def test_roundabout_starts_at_a_road_and_is_one_way() -> None:
    roads = RoadMap()
    for number, east, north in ((1, 0, 20), (2, 20, 0), (3, 0, -20), (4, -20, 0)):
        roads.point(number, east, north)
    roads.point(5, 200, 0)
    roads.point(6, -200, 0)
    # Drawn from point 1, where no road joins
    roads.road(10, [1, 2, 3, 4, 1], junction="roundabout", name="Round")
    roads.road(11, [2, 5])
    roads.road(12, [6, 4])
    network = roads.build()

    assert get_points(network, 10) == [(2, 4), (4, 2)]
    assert all(s.attributes.oneway for s in find_segments(network, 10))
    assert get_kinds(network) == {2: "junction", 4: "junction", 5: "dead_end", 6: "dead_end"}
    assert network.junctions[20].name == "Round"
    assert all(segment.routable for segment in network.segments)


def test_change_of_attributes_is_no_junction() -> None:
    roads = create_cross()
    roads.road(10, [2, 1], maxspeed="50")
    roads.road(11, [1, 3], maxspeed="30")

    assert get_kinds(roads.build()) == {1: "connector", 2: "dead_end", 3: "dead_end"}


def test_roads_end_at_the_first_point_beyond_the_radius() -> None:
    roads = RoadMap()
    for number, east in enumerate((0, 4000, 6000, 8000), start=1):
        roads.point(number, east, 0)
        roads.point(number + 10, east, 50)
    roads.road(10, [1, 2, 3, 4])
    # Side roads cut the road at every point.
    for number in range(1, 5):
        roads.road(10 + number, [number, number + 10])
    network = roads.build()

    assert get_points(network, 10) == [(1, 2), (2, 3)]
    assert get_kinds(network)[3] == "boundary"
    assert 4 not in get_kinds(network)


def test_area_contains_a_road_that_only_passes_through() -> None:
    far = AREA.radius_m * 2
    roads = RoadMap()
    roads.point(1, -far, 100)
    roads.point(2, far, 100)
    roads.road(10, [1, 2])

    assert len(roads.build().segments) == 1


def test_only_the_largest_connected_part_is_routable() -> None:
    roads = create_cross()
    for number, east, north in ((6, 200, 0), (7, 900, 900), (8, 950, 900)):
        roads.point(number, east, north)
    roads.road(10, [2, 1, 3])
    roads.road(11, [4, 1, 5])
    roads.road(12, [3, 6], oneway="yes")
    roads.road(13, [7, 8])
    network = roads.build()

    excluded = {s.osm_way_id for s in network.segments if not s.routable}
    assert excluded == {12, 13}
    assert {j.osm_node_id for j in network.junctions.values() if j.routable} == {1, 2, 3, 4, 5}


def test_one_way_ring_is_connected() -> None:
    roads = create_cross()
    roads.road(10, [2, 5, 3, 4, 2], oneway="yes")
    roads.road(11, [2, 3])
    assert all(segment.routable for segment in roads.build().segments)


def test_roads_without_public_access_are_counted_but_left_out() -> None:
    roads = create_cross()
    roads.road(10, [2, 1])
    roads.road(11, [1, 3], access="private")
    network = roads.build()

    assert len(network.segments) == 1
    count, length = network.left_out["no public access for motor vehicles"]
    assert (count, length) == (1, pytest.approx(100, abs=0.01))


@pytest.mark.parametrize(
    ("tags", "excluded"),
    [
        ({}, False),
        ({"access": "private"}, True),
        # The specific key decides.
        ({"access": "private", "motor_vehicle": "yes"}, False),
        ({"access": "yes", "motorcar": "no"}, True),
        ({"access": "destination"}, False),
        ({"service": "parking_aisle"}, True),
        ({"area": "yes"}, True),
    ],
)
def test_access(tags: dict[str, str], excluded: bool) -> None:
    assert (find_exclusion(tags) is not None) is excluded


@pytest.mark.parametrize(
    ("value", "speed"),
    [("50", 50), ("50 km/h", 50), ("30 mph", 48.3), ("0", None), ("500", None), ("IN:urban", None)],
)
def test_speed_limits(value: str, speed: float | None) -> None:
    assert parse_speed(value) == speed


@pytest.mark.parametrize(
    ("value", "lanes"), [("2", 2), ("0", None), ("99", None), ("2;3", None), ("²", None)]
)
def test_lanes(value: str, lanes: int | None) -> None:
    assert parse_lanes(value) == lanes


def test_missing_values_are_marked_as_assumed() -> None:
    mapped = read_attributes(
        {"highway": "primary", "oneway": "no", "lanes": "4", "maxspeed": "60", "bridge": "no"}
    )
    missing = read_attributes({"highway": "primary"})
    invalid = read_attributes({"highway": "primary", "lanes": "many", "maxspeed": "fast"})

    assert (mapped.lanes, mapped.speed_kmh) == (4, 60)
    assert (missing.lanes, missing.speed_kmh, missing.oneway) == (2, 50, False)
    for name in ("oneway_assumed", "lanes_assumed", "speed_assumed", "bridge_assumed"):
        assert not getattr(mapped, name)
        assert getattr(missing, name)
    assert invalid.invalid == ("lanes", "maxspeed")
    assert (invalid.lanes, invalid.speed_kmh) == (2, 50)


def test_motorway_direction_follows_from_its_class() -> None:
    motorway = read_attributes({"highway": "motorway"})
    assert motorway.oneway and not motorway.oneway_assumed


def test_every_class_has_an_assumed_speed() -> None:
    assert set(ASSUMED_SPEED_KMH) == set(ROAD_CLASSES)


def test_names_are_compared_without_spaces_and_punctuation() -> None:
    assert simplify_text("M.G. Road") == simplify_text("mg road")


def test_travel_time_uses_the_speed() -> None:
    roads = create_cross()
    roads.road(10, [2, 1], maxspeed="36")
    [segment] = roads.build().segments
    assert math.isclose(segment.travel_seconds, 10, abs_tol=0.01)
