import math
import random
import time

import pytest
from app.routing import emissions
from app.routing.alternatives import OVERLAP_LIMIT, find_alternatives, get_overlap
from app.routing.directions import describe_route
from app.routing.graph import RoadGraph
from app.routing.search import SearchTimeoutError, close, search
from app.routing.weights import build_weights, get_stored_speeds

from routing_map import RoutingMap, find, get_roads, get_weights, snap


def create_square(**options: bool) -> RoutingMap:
    """A square with 100 m sides: a and b below, d and c above.

    Road 1 is a-b, 2 is b-c, 3 is c-d and 4 is d-a.
    """
    roads = RoutingMap(a=(0, 0), b=(100, 0), c=(100, 100), d=(0, 100))
    for number, (start, end) in enumerate(("ab", "bc", "cd", "da"), 1):
        roads.road(number, start, end, **options)
    return roads


def test_shortest_way_on_a_square() -> None:
    graph = create_square().build()
    path = find(graph, (50, 0), (100, 30))

    assert get_roads(graph, path) == [1, 2]
    assert path is not None and path.cost == pytest.approx(80, abs=0.01)


def test_one_way_roads_are_followed_in_their_direction() -> None:
    graph = create_square(oneway=True).build()

    assert get_roads(graph, find(graph, (50, 0), (100, 30))) == [1, 2]
    back = find(graph, (100, 30), (50, 0))
    assert get_roads(graph, back) == [2, 3, 4, 1]
    assert back is not None and back.cost == pytest.approx(320, abs=0.01)


def test_start_and_destination_on_the_same_road() -> None:
    for oneway, there, back in ((False, 40, 40), (True, 40, 360)):
        graph = create_square(oneway=oneway).build()
        for start, end, length in ((30, 70, there), (70, 30, back)):
            path = find(graph, (start, 0), (end, 0))
            assert path is not None
            assert path.cost == pytest.approx(length, abs=0.01)
            assert sum(leg.length_m for leg in path.legs) == pytest.approx(length, abs=0.01)


def test_start_and_destination_at_the_same_place() -> None:
    graph = create_square().build()
    path = find(graph, (30, 0), (30, 0))
    assert path is not None and path.cost == 0


def test_the_way_round_can_be_faster_on_the_same_road() -> None:
    roads = create_square(speed=100)
    roads.segments.clear()
    roads.road(1, "a", "b", speed=5)
    for number, (start, end) in enumerate(("bc", "cd", "da"), 2):
        roads.road(number, start, end, speed=100)
    graph = roads.build()
    path = find(graph, (5, 0), (95, 0), get_weights(graph, "fastest"))
    assert get_roads(graph, path) == [1, 4, 3, 2]


def create_crossing() -> RoutingMap:
    """Four roads at m: 1 from the west, 2 to the north, 3 to the east, 4 to the south.

    Road 5 joins the ends in the east and north. The south is a distant dead end, so
    turning round there never pays off.
    """
    roads = RoutingMap(w=(-100, 0), m=(0, 0), n=(0, 100), e=(100, 0), s=(0, -400))
    for number, (start, end) in enumerate(("wm", "mn", "me", "ms", "en"), 1):
        roads.road(number, start, end)
    return roads


def test_forbidden_turn_is_avoided() -> None:
    roads = create_crossing()
    graph = roads.build()
    assert get_roads(graph, find(graph, (-50, 0), (0, 50))) == [1, 2]

    roads.restrict("no_left_turn", 1, "m", 2)
    graph = roads.build()
    assert get_roads(graph, find(graph, (-50, 0), (0, 50))) == [1, 3, 5, 2]
    # Other turns onto the road stay possible, also in the opposite direction.
    assert get_roads(graph, find(graph, (50, 0), (0, 50))) == [3, 2]
    assert get_roads(graph, find(graph, (0, 50), (-50, 0))) == [2, 1]


def test_only_permitted_turn_excludes_the_others() -> None:
    roads = create_crossing()
    roads.restrict("only_straight_on", 1, "m", 3)
    graph = roads.build()

    assert get_roads(graph, find(graph, (-50, 0), (50, 0))) == [1, 3]
    # South is reached through the loop, which comes back to the junction by road 2.
    assert get_roads(graph, find(graph, (-50, 0), (0, -50))) == [1, 3, 5, 2, 4]


def test_no_turning_round_at_junctions() -> None:
    roads = create_crossing()
    roads.segments = roads.segments[:4]
    roads.restrict("no_left_turn", 1, "m", 2)
    graph = roads.build()
    # The first chance to turn round is at a dead end.
    assert get_roads(graph, find(graph, (-50, 0), (0, 50)))[0:2] in ([1, 3], [1, 4])


def test_closed_gate_blocks_the_road_and_both_sides_stay_reachable() -> None:
    roads = create_square()
    roads.gate("closed", segment=1, position=(50, 0))
    graph = roads.build()

    path = find(graph, (40, 0), (60, 0))
    assert path is not None and path.cost == pytest.approx(380, abs=0.01)
    near = find(graph, (10, 0), (40, 0))
    assert near is not None and near.cost == pytest.approx(30, abs=0.01)


def test_closed_gate_at_a_junction_blocks_passing() -> None:
    roads = create_square()
    roads.gate("closed", at="b")
    graph = roads.build()
    assert get_roads(graph, find(graph, (50, 0), (100, 50))) == [1, 4, 3, 2]


@pytest.mark.parametrize(("access", "seconds"), [("open", 2), ("unclear", 62)])
def test_other_gates_can_be_passed(access: str, seconds: float) -> None:
    roads = RoutingMap(a=(0, 0), b=(100, 0))
    roads.road(1, "a", "b")
    roads.gate(access, segment=1, position=(50, 0))
    graph = roads.build()
    path = find(graph, (40, 0), (60, 0), get_weights(graph, "fastest"))
    assert path is not None and path.cost == pytest.approx(seconds, abs=0.01)


def test_closure_changes_the_route_and_leaves_the_graph_alone() -> None:
    graph = create_square().build()
    weights = get_weights(graph)
    before = weights.arcs.copy()
    closed = close(weights, graph, [2])

    assert get_roads(graph, find(graph, (50, 0), (90, 100), closed)) == [1, 4, 3]
    assert get_roads(graph, find(graph, (50, 0), (90, 100), weights)) == [1, 2, 3]
    assert weights.arcs == before


def test_unreachable_places() -> None:
    roads = RoutingMap(a=(0, 0), b=(100, 0), c=(0, 500), d=(100, 500), e=(200, 0))
    roads.road(1, "a", "b")
    roads.road(2, "c", "d")
    roads.road(3, "b", "e", oneway=True)
    graph = roads.build()

    assert find(graph, (50, 0), (50, 500)) is None
    # The one-way road can be entered, but it has no way on.
    assert find(graph, (50, 0), (150, 0)) is not None
    assert find(graph, (150, 0), (50, 0)) is None


def test_objectives_prefer_different_roads() -> None:
    # From s to t either straight on at 15 km/h or through c at 60 km/h
    roads = RoutingMap(s=(-100, 0), a=(0, 0), b=(1000, 0), t=(1100, 0), c=(500, 400))
    roads.road(1, "s", "a")
    roads.road(2, "a", "b", speed=15)
    roads.road(3, "a", "c", speed=60)
    roads.road(4, "c", "b", speed=60)
    roads.road(5, "b", "t")
    graph = roads.build()

    routes = {
        name: get_roads(graph, find(graph, (-50, 0), (1050, 0), get_weights(graph, name)))
        for name in ("shortest", "fastest", "lowest_emissions")
    }
    assert routes["shortest"] == [1, 2, 5]
    assert routes["fastest"] == routes["lowest_emissions"] == [1, 3, 4, 5]


def create_grid(size: int, seed: int) -> RoadGraph:
    generator = random.Random(seed)
    roads = RoutingMap(
        **{
            f"n{x}_{y}": (
                x * 100 + generator.uniform(-30, 30),
                y * 100 + generator.uniform(-30, 30),
            )
            for x in range(size)
            for y in range(size)
        }
    )
    number = 0
    for x in range(size):
        for y in range(size):
            for other in ((x + 1, y), (x, y + 1)):
                if max(other) < size and generator.random() < 0.9:
                    number += 1
                    roads.road(
                        number,
                        f"n{x}_{y}",
                        f"n{other[0]}_{other[1]}",
                        speed=generator.choice([20, 30, 50]),
                        oneway=generator.random() < 0.3,
                    )
    return roads.build()


@pytest.mark.parametrize("objective", ["fastest", "shortest", "lowest_emissions"])
def test_both_algorithms_agree(objective: str) -> None:
    graph = create_grid(10, 1)
    weights = get_weights(graph, objective)
    generator = random.Random(2)
    for _ in range(60):
        start, end = (
            (generator.uniform(0, 900), generator.uniform(0, 900)) for _ in range(2)
        )
        find(graph, start, end, weights)


def test_estimate_stays_valid_with_other_speeds() -> None:
    graph = create_grid(8, 3)
    speeds = [
        speed * (4 if arc % 7 == 0 else 0.5)
        for arc, speed in enumerate(get_stored_speeds(graph))
    ]
    weights = build_weights(graph, speeds, "fastest")
    generator = random.Random(4)
    for _ in range(60):
        start, end = (
            (generator.uniform(0, 700), generator.uniform(0, 700)) for _ in range(2)
        )
        find(graph, start, end, weights)


def test_search_stops_at_the_deadline() -> None:
    graph = create_grid(40, 5)
    ends = snap(graph, 0, 0), snap(graph, 3900, 3900)
    with pytest.raises(SearchTimeoutError):
        search(
            graph,
            get_weights(graph),
            *ends,
            estimate=False,
            deadline=time.monotonic() - 1,
        )


def create_ladder(middle: float) -> RoadGraph:
    """Two ways from a to b: straight on, or through c at the given distance."""
    roads = RoutingMap(
        s=(-100, 0), a=(0, 0), b=(1000, 0), t=(1100, 0), c=(500, middle)
    )
    for number, ends in enumerate(("sa", "ab", "bt", "ac", "cb"), 1):
        roads.road(number, *ends)
    return roads.build()


def test_alternatives_are_different_and_not_much_worse() -> None:
    graph = create_ladder(300)
    weights = get_weights(graph)
    ends = snap(graph, -50, 0), snap(graph, 1050, 0)
    best = search(graph, weights, *ends).path
    assert best is not None
    others = find_alternatives(graph, weights, *ends, best, 2)

    assert [get_roads(graph, path) for path in others] == [[1, 4, 5, 3]]
    assert get_overlap(graph, best, others[0]) == pytest.approx(100 / 1100, abs=0.001)
    assert get_overlap(graph, best, others[0]) <= OVERLAP_LIMIT
    assert others[0].cost == pytest.approx(100 + 2 * math.hypot(500, 300), abs=0.01)


def test_no_alternative_if_the_other_way_is_much_longer() -> None:
    graph = create_ladder(900)
    weights = get_weights(graph)
    ends = snap(graph, -50, 0), snap(graph, 1050, 0)
    best = search(graph, weights, *ends).path
    assert best is not None
    assert find_alternatives(graph, weights, *ends, best, 2) == []


def test_fuel_curve() -> None:
    # Worked out by hand from the published values: litres per km times grams per litre
    litres = 0.4519468 / 50 + 0.096046026 - 0.0010940781 * 50 + 7.24599146e-6 * 2500
    assert emissions.get_grams_per_metre(50) == pytest.approx(litres * 2.2290632, rel=1e-6)
    # Slow driving needs more fuel per kilometre, and the curve ends at 10 km/h.
    assert emissions.get_grams_per_metre(10) > emissions.get_grams_per_metre(30)
    assert emissions.get_grams_per_metre(5) == emissions.get_grams_per_metre(10)


def test_directions_name_turns_and_roads() -> None:
    roads = RoutingMap(
        a=(0, 0), b=(300, 0), c=(600, 0), d=(600, 300), e=(900, 0), f=(600, -300)
    )
    roads.road(1, "a", "b", name="West Road")
    roads.road(2, "b", "c", name="West Road")
    roads.road(3, "c", "d", name="North Street")
    roads.road(4, "c", "e", name="East Road")
    roads.road(5, "c", "f")
    graph = roads.build()

    def describe(end: tuple[float, float]) -> list[str]:
        path = find(graph, (100, 0), end)
        assert path is not None
        return [step.instruction for step in describe_route(graph, path)]

    end = "Arrive at the destination"
    assert describe((600, 200)) == [
        "Head east on West Road",
        "Turn left onto North Street",
        end,
    ]
    assert describe((600, -200)) == [
        "Head east on West Road",
        "Turn right onto an unnamed residential road",
        end,
    ]
    assert describe((800, 0)) == [
        "Head east on West Road",
        "Continue onto East Road",
        end,
    ]


def test_directions_at_a_roundabout() -> None:
    # Clockwise, as in India: from the south to the west, the north and the east
    roads = RoutingMap(
        s=(0, -300), w=(-300, 0), n=(0, 300), e=(300, 0),
        rs=(0, -20), rw=(-20, 0), rn=(0, 20), re=(20, 0),
    )
    ring = (("rs", "rw"), ("rw", "rn"), ("rn", "re"), ("re", "rs"))
    for number, ends in enumerate(ring, 1):
        roads.road(number, *ends, oneway=True, roundabout=True, name="Temple Circle")
    names = {"s": "South", "w": "West", "n": "North", "e": "East"}
    for number, (end, name) in enumerate(names.items(), 5):
        roads.road(number, end, f"r{end}", name=f"{name} Road")
    graph = roads.build()
    path = find(graph, (0, -200), (0, 200))
    assert path is not None
    assert [step.instruction for step in describe_route(graph, path)] == [
        "Head north on South Road",
        "Enter Temple Circle",
        "Take exit 2 onto North Road",
        "Arrive at the destination",
    ]
