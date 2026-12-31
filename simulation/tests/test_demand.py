from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import change
from simulation.assumptions import VEHICLES, Assumptions, check, read_assumptions
from simulation.demand import (
    Terminals,
    build_terminals,
    find_usable_edges,
    generate_reference_trips,
    generate_trips,
    summarise_trips,
    write_trips,
)
from simulation.errors import SimulationError
from simulation.matching import Matcher


@pytest.fixture(scope="module")
def terminals(matcher: Matcher, assumptions: Assumptions) -> dict[str, Terminals]:
    return {
        "light": build_terminals(matcher, assumptions, "passenger"),
        "heavy": build_terminals(matcher, assumptions, "bus"),
    }


@pytest.fixture(scope="module")
def many(assumptions: Assumptions) -> Assumptions:
    return change(assumptions, demand__daily_trips=50_000)


def test_the_real_assumptions_are_complete_and_marked() -> None:
    assumptions = read_assumptions()
    assert len(assumptions.seeds) >= 5
    for entry in assumptions.entries.values():
        assert entry.reason
        assert (entry.basis == "sourced") == (entry.source is not None)
        if entry.source:
            assert entry.source.startswith("https://")


@pytest.mark.parametrize(
    "values",
    [
        {"demand__hourly_shares": [1.0]},
        {"demand__vehicle_mix_main": {"two_wheeler": 0.9, "car": 0.9}},
        {"demand__through_share_other": {"bus": 1.0}},
        {"runs__seeds": [1, 1]},
    ],
)
def test_unusable_assumptions_are_refused(assumptions: Assumptions, values: dict) -> None:
    with pytest.raises(SimulationError):
        check(change(assumptions, **values))


def test_the_version_follows_the_values(assumptions: Assumptions) -> None:
    assert change(assumptions, runs__seeds=[1, 2]).version == assumptions.version
    assert change(assumptions, runs__seeds=[1, 3]).version != assumptions.version


def test_trips_follow_the_assumptions(
    terminals: dict[str, Terminals], many: Assumptions
) -> None:
    trips = generate_trips(terminals, many, 1)
    summary = summarise_trips(trips, many)
    assert summary["trips"] == 50_000
    shares = many["demand.hourly_shares"]
    assert np.allclose(np.array(summary["by_hour"]) / 50_000, shares, atol=0.01)
    for name in VEHICLES:
        assert summary["by_vehicle"][name] / 50_000 == pytest.approx(
            many.vehicle_mix[name], abs=0.01
        )
    through = trips["kind"].eq("through").groupby(trips["vehicle"]).mean()
    for name, share in many.through_shares.items():
        assert through[name] == pytest.approx(share, abs=0.03)
    # The warm-up lasts half an hour with the traffic of the first hour.
    assert summary["warm_up_trips"] == round(50_000 * shares[0] / 2)
    assert trips["depart"].min() >= many.start_seconds
    assert trips["depart"].is_monotonic_increasing


def test_the_morning_leads_in_and_the_evening_out(
    terminals: dict[str, Terminals], many: Assumptions
) -> None:
    trips = generate_trips(terminals, many, 1)
    hours = trips["depart"] // 3600
    morning = trips[hours < 12]["kind"].value_counts()
    evening = trips[hours >= 16]["kind"].value_counts()
    assert morning["inbound"] > 1.5 * morning["outbound"]
    assert evening["outbound"] > 1.5 * evening["inbound"]


def test_trips_use_roads_that_suit_them(
    matcher: Matcher, terminals: dict[str, Terminals], many: Assumptions
) -> None:
    trips = generate_trips(terminals, many, 1)
    edges = matcher.network.edges
    through = trips[trips["kind"] == "through"]
    gateways = {str(node) for node in matcher.study.gateways}
    assert {edges[edge].start for edge in through["origin"].unique()} <= gateways
    assert {edges[edge].end for edge in through["destination"].unique()} <= gateways
    heavy = trips[trips["vehicle"].isin(["bus", "truck"])]
    for edge in pd.unique(heavy[["origin", "destination"]].to_numpy().ravel()):
        assert "bus" in edges[edge].vehicle_classes
    assert (through["origin"] != through["destination"]).all()


def test_turns_closed_to_large_vehicles_are_respected(
    matcher: Matcher, assumptions: Assumptions
) -> None:
    network = matcher.network
    light = frozenset({"passenger", "taxi", "motorcycle"})
    # Large vehicles can no longer leave the northern road at the ring.
    limits = {("-20000", end): light for end in network.connections["-20000"]}
    limited = replace(network, turn_limits=limits)
    assert limited.list_following("-20000", "bus") == []
    assert limited.list_following("-20000", "passenger")
    assert "-20000" in find_usable_edges(network, "bus")[0]
    assert "-20000" not in find_usable_edges(limited, "bus")[0]
    assert "-20000" in find_usable_edges(limited, "passenger")[0]


def test_the_seed_decides_the_trips(
    terminals: dict[str, Terminals], assumptions: Assumptions
) -> None:
    first = generate_trips(terminals, assumptions, 7)
    pd.testing.assert_frame_equal(first, generate_trips(terminals, assumptions, 7))
    assert not first.equals(generate_trips(terminals, assumptions, 8))


def test_reference_vehicles_visit_every_road(
    matcher: Matcher, terminals: dict[str, Terminals], assumptions: Assumptions
) -> None:
    trips = generate_reference_trips(terminals, matcher.network, assumptions, 1, 8)
    visits = trips["via"].value_counts()
    # The two halves of the street with a closed gate are dead ends that can be visited.
    assert set(visits.index) == set(matcher.network.edges)
    assert set(visits) == {assumptions["results.reference_vehicles"]}
    assert (trips["depart"].diff().dropna() == 8).all()


def test_written_trips_name_vehicle_and_roads(
    terminals: dict[str, Terminals], assumptions: Assumptions, tmp_path: Path
) -> None:
    trips = generate_trips(terminals, assumptions, 1)
    write_trips(trips, assumptions, tmp_path / "trips.xml")
    text = (tmp_path / "trips.xml").read_text(encoding="utf-8")
    assert text.count("<trip ") == len(trips)
    assert text.count("<vType ") == len(VEHICLES)
    assert f'from="{trips["origin"][0]}"' in text
