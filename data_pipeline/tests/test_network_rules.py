import pytest

from data_pipeline.network.rules import check_rules, find_rules, read_gate_access
from road_map import RoadMap, create_cross


@pytest.mark.parametrize(
    ("tags", "access"),
    [
        ({"access": "private"}, "closed"),
        ({"access": "no"}, "closed"),
        ({"locked": "yes"}, "closed"),
        ({"access": "permissive"}, "open"),
        # The specific key decides.
        ({"access": "private", "motorcar": "yes"}, "open"),
        ({"access": "yes", "motor_vehicle": "no"}, "closed"),
        ({"foot": "yes"}, "unclear"),
        ({}, "unclear"),
    ],
)
def test_gate_access(tags: dict[str, str], access: str) -> None:
    assert read_gate_access({"barrier": "gate", **tags}) == access


def test_points_are_found_at_junctions_and_within_segments() -> None:
    roads = create_cross()
    roads.point(6, 50, 0, barrier="gate")
    roads.point(7, 300, 300, barrier="gate", access="private")
    roads.point(8, -50, 0, barrier="entrance")
    roads.elements[0]["tags"] = {"highway": "traffic_signals"}
    roads.road(10, [2, 8, 1, 6, 3])
    roads.road(11, [4, 1, 5])
    rules = find_rules(roads.build(), roads.elements)

    places = {p.osm_node_id: (p.kind, p.junction_id, p.segment_id) for p in rules.points}
    assert places == {1: ("traffic_signals", 10, None), 6: ("gate", None, 10001)}
    # The entrance has no gate, and the second gate is on no stored road.
    assert rules.gates_elsewhere == 1


def create_turn(kind: str = "no_left_turn", **tags: str) -> RoadMap:
    roads = create_cross()
    roads.road(10, [2, 1])
    roads.road(11, [1, 3])
    roads.road(12, [1, 5])
    roads.restrict(20, kind, 10, 1, 12, **tags)
    return roads


def test_restriction_is_tied_to_its_junction() -> None:
    roads = create_turn()
    [restriction] = find_rules(roads.build(), roads.elements).restrictions

    assert restriction.problem is None
    assert (restriction.junction_id, restriction.from_way_id, restriction.to_way_id) == (
        10,
        10,
        12,
    )


@pytest.mark.parametrize(
    ("kind", "tags", "problem"),
    [
        ("no_left_turn", {"except": "motorcar;bus"}, "does not apply to cars"),
        ("", {}, "limited to certain times or vehicles"),
    ],
)
def test_restrictions_for_others_are_not_applied(
    kind: str, tags: dict[str, str], problem: str
) -> None:
    roads = create_turn(kind, **tags)
    [restriction] = find_rules(roads.build(), roads.elements).restrictions
    assert restriction.problem == problem


def test_direction_of_a_road_through_the_junction_is_not_guessed() -> None:
    roads = create_cross()
    roads.road(10, [2, 1, 3])
    roads.road(12, [1, 5])
    roads.restrict(20, "no_left_turn", 10, 1, 12)
    [restriction] = find_rules(roads.build(), roads.elements).restrictions
    assert restriction.problem == "one of its roads passes through the junction"


def test_unusable_restrictions_are_reported() -> None:
    roads = create_turn()
    roads.restrict(21, "no_left_turn", 10, 1, 99)
    roads.restrict(22, "no_left_turn", 10, 1, 12)
    roads.elements[-1]["members"][1]["type"] = "way"
    rules = find_rules(roads.build(), roads.elements)

    assert [r.problem for r in rules.restrictions] == [
        None,
        "its roads do not meet in the network",
        "spans more than one junction",
    ]
    finding = check_rules(rules)
    assert finding.level == "warning"
    assert "1 turn restrictions apply and 2 cannot be used" in finding.message
