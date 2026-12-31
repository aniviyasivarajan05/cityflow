from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pytest

from conftest import GATED_STREET, RESTRICTED, create_study
from simulation.errors import SimulationError
from simulation.matching import (
    Matcher,
    check_driving_side,
    check_ring,
    check_turns,
    list_guessed_junctions,
)
from simulation.network import StudyArea, measure_turn
from simulation.stages import RING_NAME, check_network


def rematch(matcher: Matcher, edge: str, **changes: object) -> str | None:
    """The reason why a changed edge is refused."""
    return matcher.match(replace(matcher.network.edges[edge], **changes)).reason


def test_every_segment_is_matched_in_its_directions(matcher: Matcher) -> None:
    summary = matcher.summarise()
    assert summary["matched_segments"] == summary["segments"] == 16
    assert summary["matched_length_share"] == 1
    assert summary["unmatched"] == {}
    assert summary["projection_error_m"] < 0.1
    for segment in matcher.study.segments:
        directions = {match.backward for match in matcher.by_segment[segment.id]}
        assert directions == ({False} if segment.oneway else {False, True})


def test_a_changed_edge_is_refused_instead_of_guessed(matcher: Matcher) -> None:
    edge = matcher.network.edges["20000"]
    assert rematch(matcher, "20000") is None
    assert rematch(matcher, "20000", origin="20000 20010") == "the edge combines several roads"
    assert rematch(matcher, "20000", shape=edge.shape[::-1]) == "the direction differs"
    assert rematch(matcher, "20000", shape=edge.shape + 100) == "an end is too far away"
    detour = np.insert(edge.shape, 1, edge.shape.mean(axis=0) + [30, 0], axis=0)
    assert rematch(matcher, "20000", shape=detour) == "the shape differs"
    unknown = replace(edge, id="99990", origin="99990")
    assert matcher.match(unknown).reason == "there is no segment with this number"
    named = replace(edge, id="J1_J2")
    assert matcher.match(named).reason == "the edge has no road number"


def test_an_edge_against_a_oneway_road_is_refused(matcher: Matcher) -> None:
    edge = matcher.network.edges["10000"]
    against = replace(edge, id="-10000", shape=edge.shape[::-1])
    assert matcher.match(against).reason == "the segment is one-way in the other direction"


def test_a_segment_with_a_refused_edge_is_not_complete(matcher: Matcher) -> None:
    network = replace(matcher.network, edges=dict(matcher.network.edges))
    edge = network.edges["20000"]
    network.edges["20000"] = replace(edge, shape=edge.shape[::-1])
    changed = Matcher(matcher.study, network)
    assert not changed.is_complete(2000)
    assert changed.summarise()["unmatched"]["the direction differs"]["segments"] == 1


def test_a_missing_edge_is_reported(matcher: Matcher) -> None:
    network = replace(matcher.network, edges=dict(matcher.network.edges))
    del network.edges["-20000"]
    changed = Matcher(matcher.study, network)
    assert not changed.is_complete(2000)
    assert changed.explain(2000) == "no edge was built"


def test_traffic_drives_on_the_left_and_clockwise(matcher: Matcher) -> None:
    assert matcher.network.lefthand
    sides = check_driving_side(matcher.network)
    assert sides["left"] > 0
    assert sides["right"] == 0
    ring = check_ring(matcher.network, matcher, RING_NAME)
    assert (ring["closed"], ring["clockwise"]) == (True, True)
    # Lanes end where a junction begins, so they are shorter than the ring.
    assert ring["length_m"] == pytest.approx(2 * np.pi * 60, rel=0.2)


def test_a_ring_in_the_other_direction_is_noticed(
    make_matcher: Callable[[StudyArea], Matcher],
) -> None:
    matcher = make_matcher(create_study(clockwise=False))
    ring = check_ring(matcher.network, matcher, RING_NAME)
    assert (ring["closed"], ring["clockwise"]) == (True, False)


def test_the_sign_of_the_area_tells_the_direction() -> None:
    clockwise = np.array([[0, 1], [1, 0], [0, -1], [-1, 0]])
    assert measure_turn(clockwise) < 0 < measure_turn(clockwise[::-1])


def test_restrictions_and_gates_are_respected(matcher: Matcher) -> None:
    turns = check_turns(matcher.network, matcher)
    assert (turns["restrictions"], turns["restrictions_broken"]) == (1, 0)
    assert turns["missing_turns"] == 0

    connections = matcher.network.connections
    start, end = (
        {match.edge for match in matcher.by_segment[number]} for number in RESTRICTED
    )
    assert not any(b in connections[a] for a in start for b in end)
    # A closed gate divides the street into two dead ends.
    parts = {match.edge.lstrip("-") for match in matcher.by_segment[GATED_STREET]}
    assert parts == {"50000", "50001"}
    for edge in ("50000", "-50000"):
        assert not connections[edge] & {"50001", "-50001"}


def test_a_connection_against_a_restriction_is_noticed(matcher: Matcher) -> None:
    connections = {edge: set(ends) for edge, ends in matcher.network.connections.items()}
    connections["-30000"].add("-50030")
    network = replace(matcher.network, connections=connections)
    assert check_turns(network, Matcher(matcher.study, network))["restrictions_broken"] == 1


def test_guessed_junctions_are_listed(matcher: Matcher) -> None:
    rows = {row["junction"]: row for row in list_guessed_junctions(matcher.network, matcher)}
    signal = rows["120"]
    assert signal["signals"]
    assert signal["signal_position_mapped"]
    assert signal["roads_with_assumed_lanes"] == 2
    assert not rows["130"]["signals"]


@pytest.mark.parametrize(
    ("part", "values", "message"),
    [
        ("driving_side", {"left": 5, "right": 1}, "left"),
        ("ring", {"clockwise": False}, "clockwise"),
        ("turns", {"restrictions_broken": 1}, "restriction"),
        ("matching", {"matched_length_share": 0.5}, "matched"),
    ],
)
def test_a_wrong_network_stops_the_workflow(part: str, values: dict, message: str) -> None:
    results = {
        "lefthand": True,
        "driving_side": {"left": 5, "right": 0},
        "ring": {"clockwise": True},
        "turns": {"restrictions_broken": 0},
        "matching": {"matched_length_share": 1.0},
    }
    check_network(results)
    with pytest.raises(SimulationError, match=message):
        check_network(results | {part: values})
