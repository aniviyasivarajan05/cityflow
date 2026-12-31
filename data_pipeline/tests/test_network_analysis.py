import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.network import analysis
from data_pipeline.network.analysis import (
    calculate_betweenness,
    rank_junctions,
    summarise_network,
)
from data_pipeline.network.graph import mark_routable
from data_pipeline.network.rules import find_rules
from data_pipeline.network.validation import validate_network
from road_map import RoadMap, create_cross


def create_square() -> RoadMap:
    """Corners 1 to 4, each with a dead end. The way over corner 2 is faster than over 4.

    The sides are 1,000 m long, except that 4 is closer to 1 than to 3.
    """
    roads = RoadMap()
    corners = {1: (0, 0), 2: (1000, 0), 3: (1000, 1000), 4: (0, 900)}
    for number, (east, north) in corners.items():
        roads.point(number, east, north)
        roads.point(number + 10, east + (100 if east else -100), north)
        roads.road(100 + number, [number, number + 10])
    roads.road(1, [1, 2, 3], highway="primary")
    roads.road(2, [3, 4, 1])
    return roads


def test_betweenness_of_a_cross() -> None:
    roads = create_cross()
    roads.road(10, [2, 1, 3])
    roads.road(11, [4, 1, 5])
    network = roads.build()

    assert calculate_betweenness(network) == 5
    values = {j.osm_node_id: j.betweenness for j in network.junctions.values()}
    # Every route between two of the four ends passes the centre.
    assert values == {1: 1, 2: 0, 3: 0, 4: 0, 5: 0}


def test_betweenness_follows_the_fastest_route() -> None:
    network = create_square().build()
    assert calculate_betweenness(network) == 8
    values = {j.osm_node_id: j.betweenness for j in network.junctions.values()}

    # 42 ordered pairs of the other seven places. 12 of them start or end at the dead end
    # of the corner. Corner 2 also carries the 8 routes between corners 1 and 3.
    assert values[2] == pytest.approx(20 / 42)
    assert values[4] == pytest.approx(12 / 42)


def test_betweenness_respects_one_way_roads() -> None:
    roads = create_cross()
    # A one-way ring 2 > 5 > 3 > 4 > 2 with a dead end at every corner
    roads.road(10, [2, 5, 3, 4, 2], oneway="yes")
    for number, east, north in ((12, -200, 0), (15, 0, 200), (13, 200, 0), (14, 0, -200)):
        roads.point(number, east, north)
        roads.road(100 + number, [number - 10, number])
    network = roads.build()
    calculate_betweenness(network)
    values = {j.osm_node_id: j.betweenness for j in network.junctions.values()}

    # All corners are equal. The dead end of a corner adds 12 pairs. Traffic can only go
    # round, so routes from the second to the first, the third to the first and the third
    # to the second corner after this one also pass it. With two places each: 3 * 4 = 12.
    for corner in (2, 3, 4, 5):
        assert values[corner] == pytest.approx(24 / 42)


def test_points_without_a_junction_are_no_places() -> None:
    roads = create_cross()
    roads.road(10, [2, 1], maxspeed="50")
    roads.road(11, [1, 3], maxspeed="30")
    network = roads.build()

    assert calculate_betweenness(network) == 2
    assert all(junction.betweenness is None for junction in network.junctions.values())


def test_parallel_calculation_gives_the_same_result(monkeypatch: pytest.MonkeyPatch) -> None:
    single, parallel = create_square().build(), create_square().build()
    calculate_betweenness(single)
    monkeypatch.setattr(analysis, "PARALLEL_FROM_PLACES", 0)
    monkeypatch.setattr(analysis, "PROCESSES", 2)
    calculate_betweenness(parallel)

    for number, junction in single.junctions.items():
        assert parallel.junctions[number].betweenness == pytest.approx(junction.betweenness)


def test_ranked_junctions_keep_their_distance() -> None:
    network = create_square().build()
    calculate_betweenness(network)

    rank_junctions(network, spacing_m=500)
    ranks = {j.osm_node_id: j.importance_rank for j in network.junctions.values()}
    assert {ranks[number] for number in (1, 2, 3, 4)} == {1, 2, 3, 4}
    assert ranks[11] is None

    for junction in network.junctions.values():
        junction.importance_rank = None
    rank_junctions(network, spacing_m=5000)
    assert sum(j.importance_rank is not None for j in network.junctions.values()) == 1


def test_summary_counts_lengths_sources_and_exclusions() -> None:
    roads = create_cross()
    roads.point(6, 200, 0)
    roads.point(7, 900, 900)
    roads.point(8, 1000, 900)
    roads.road(10, [2, 1, 3], highway="primary", name="Main", maxspeed="50")
    roads.road(11, [4, 1, 5])
    roads.road(12, [3, 6], oneway="yes")
    roads.road(13, [7, 8])
    network = roads.build()
    summary = summarise_network(network, mark_routable(network), 5)

    assert (summary["junctions"], summary["dead_ends"], summary["segments"]) == (1, 6, 6)
    assert summary["length_km"] == pytest.approx(0.6, abs=0.001)
    lengths = {row["road_class"]: row["length_km"] for row in summary["classes"]}
    assert lengths == {
        "primary": pytest.approx(0.2, abs=0.001),
        "residential": pytest.approx(0.4, abs=0.001),
    }
    assert summary["sources"]["speed"]["mapped_length_share"] == pytest.approx(1 / 3, abs=0.001)
    assert summary["sources"]["oneway"]["mapped_segments"] == 1
    excluded = summary["excluded"]
    assert (excluded["segments"], excluded["separate_parts"]) == (2, 1)
    assert {name: part["segments"] for name, part in excluded["reasons"].items()} == {
        "not_connected": 1,
        "one_direction_only": 1,
    }


def check(roads: RoadMap) -> dict[str, dict]:
    network = roads.build()
    rules = find_rules(network, roads.elements)
    findings = validate_network(network, rules, drive_on_left=True)
    return {
        finding.check: {"level": finding.level, **finding.details} for finding in findings
    }


@pytest.mark.parametrize(("points", "wrong"), [([1, 2, 3, 4, 1], []), ([1, 4, 3, 2, 1], [10])])
def test_roundabouts_against_the_driving_side_are_found(
    points: list[int], wrong: list[int]
) -> None:
    roads = RoadMap()
    for number, east, north in ((1, 0, 20), (2, 20, 0), (3, 0, -20), (4, -20, 0)):
        roads.point(number, east, north)
    roads.road(10, points, junction="roundabout")

    assert check(roads)["roundabouts"]["wrong_direction_ways"] == wrong


def test_repeated_roads_and_one_way_ends_are_found() -> None:
    roads = create_cross()
    roads.road(10, [2, 1])
    roads.road(11, [1, 2])
    roads.road(12, [1, 3], oneway="yes", maxspeed="fast")
    found = check(roads)

    assert found["duplicates"]["segments"] == [[10000, 11000]]
    assert found["one_way_ends"]["osm_nodes"] == [3]
    assert found["tags"]["invalid_ways"] == {"maxspeed": 1}


def test_crossings_are_separated_by_level() -> None:
    roads = create_cross()
    roads.point(6, -100, 50)
    roads.point(7, 100, 50)
    roads.road(10, [2, 3])
    roads.road(11, [4, 5])
    roads.road(12, [6, 7], bridge="yes")
    found = check(roads)["crossings"]

    assert (found["different_levels"], found["unconnected"]) == (1, 1)
    assert found["ways"] == [[10, 11]]


def test_area_without_roads_is_rejected() -> None:
    with pytest.raises(PipelineError, match="no roads"):
        check(RoadMap())
