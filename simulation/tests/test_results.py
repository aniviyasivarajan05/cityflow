from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from simulation.aggregation import (
    MINUTES,
    calculate_free_flow,
    calculate_seed,
    combine_edges,
    summarise_network,
    summarise_segments,
)
from simulation.outputs import (
    find_longest_gridlock,
    read_edges,
    read_statistics,
    read_steps,
    read_stops,
    read_test_cars,
    read_warnings,
    subtract_stops,
)

EDGES = """<meandata>
  <interval begin="21600.00" end="22500.00" id="roads">
    <edge id="10" sampledSeconds="100.00" waitingTime="20.00" speed="5.00" departed="1"
      arrived="0" entered="9" left="10" teleported="2"/>
    <edge id="-10" sampledSeconds="50.00" waitingTime="0.00" speed="10.00" departed="0"
      arrived="1" entered="5" left="4"/>
  </interval>
  <interval begin="22500.00" end="23400.00" id="roads">
    <edge id="10" sampledSeconds="0.00" waitingTime="0.00" departed="0" arrived="0"
      entered="0" left="0"/>
  </interval>
</meandata>"""
STATISTICS = """<statistics>
  <performance clockDuration="10.00" vehicleUpdatesPerSecond="500.00"/>
  <vehicles loaded="110" inserted="100" running="7" waiting="10"/>
  <teleports total="6" jam="1" yield="2" wrongLane="3"/>
  <safety collisions="4" emergencyStops="5" emergencyBraking="1"/>
  <vehicleTripStatistics count="93" routeLength="900.5" duration="120.5" timeLoss="20.5"
    departDelay="0.5" totalTravelTime="11206"/>
</statistics>"""
MATCHES = pd.DataFrame(
    [("10", 1, False), ("-10", 1, True), ("20#0", 2, False), ("20#1", 2, False)],
    columns=["edge", "segment_id", "backward"],
)


@pytest.fixture
def edges(tmp_path: Path) -> pd.DataFrame:
    path = tmp_path / "edges.xml"
    path.write_text(EDGES, encoding="utf-8")
    return read_edges(path)


def test_edges_are_read_by_interval(edges: pd.DataFrame) -> None:
    assert edges["minute"].tolist() == [360, 360, 375]
    first = edges.iloc[0]
    assert (first["edge"], first["metres"], first["waiting_s"]) == ("10", 500, 20)
    assert (first["vehicles"], first["teleported"]) == (10, 2)
    assert edges.iloc[2]["seconds"] == 0


def test_statistics_and_steps_are_read(tmp_path: Path) -> None:
    path = tmp_path / "statistics.xml"
    path.write_text(STATISTICS, encoding="utf-8")
    values = read_statistics(path)
    assert values["teleports"] == {"total": 6, "jam": 1, "yield": 2, "wrongLane": 3}
    assert (values["inserted"], values["collisions"]) == (100, 4)
    assert values["vehicle_seconds"] == 5000

    path.write_text(
        '<summary><step time="21600.00" running="10" halting="3"/></summary>',
        encoding="utf-8",
    )
    assert read_steps(path).to_dict("records") == [
        {"minute": 360, "running": 10, "standing": 3}
    ]


def test_gridlock_is_the_longest_time_with_standing_vehicles() -> None:
    steps = pd.DataFrame(
        {
            "minute": range(8),
            "running": [200] * 7 + [20],
            "standing": [100, 0, 150, 150, 150, 0, 100, 20],
        }
    )
    assert find_longest_gridlock(steps) == 3
    assert find_longest_gridlock(steps.assign(standing=0)) == 0


def test_directions_are_combined_by_time_and_distance(edges: pd.DataFrame) -> None:
    row = combine_edges(edges, MATCHES).iloc[0]
    # 1000 m in 150 s, not the average of the two speeds
    assert row["metres"] / row["seconds"] == pytest.approx(1000 / 150)
    assert row["vehicles"] == 15


def test_parts_of_a_divided_edge_count_vehicles_once() -> None:
    rows = pd.DataFrame(
        [("20#0", 360, 10, 100, 0, 8, 0), ("20#1", 360, 10, 100, 0, 7, 0), ("x", 360, *[9] * 5)],
        columns=["edge", "minute", "seconds", "metres", "waiting_s", "vehicles", "teleported"],
    )
    combined = combine_edges(rows, MATCHES)
    assert combined["segment_id"].tolist() == [2]
    assert combined.iloc[0]["vehicles"] == 8
    assert combined.iloc[0]["metres"] == 200


def make_seed(speed: float, vehicles: int, waiting: float = 0) -> pd.DataFrame:
    """One segment with traffic at 06:00 only. The other one has none."""
    rows = pd.DataFrame(
        {
            "segment_id": [1],
            "minute": [360],
            "seconds": [100.0],
            "metres": [100 * speed / 3.6],
            "waiting_s": [waiting],
            "teleported": [0],
            "vehicles": [vehicles],
        }
    )
    free_flow = pd.Series({1: 40.0, 2: 40.0}, name="free_flow_kmh")
    return calculate_seed(rows, free_flow.rename_axis("segment_id"))


def test_empty_intervals_have_no_speed() -> None:
    seed = make_seed(20, 10, waiting=450)
    assert len(seed) == 2 * len(MINUTES)
    busy, empty = seed.loc[(1, 360)], seed.loc[(2, 360)]
    assert busy["speed_ratio"] == pytest.approx(0.5)
    assert busy["queue_vehicles"] == pytest.approx(0.5)
    assert busy["waiting_seconds"] == pytest.approx(45)
    assert empty["vehicles"] == 0
    assert np.isnan(empty["speed_kmh"])


def test_the_spread_between_seeds_is_kept() -> None:
    table = summarise_segments([make_seed(20, 10), make_seed(30, 14)])
    row = table.set_index(["segment_id", "minute"]).loc[(1, 360)]
    assert row["speed_kmh"] == pytest.approx(25)
    assert row["speed_sd"] == pytest.approx(np.std([20, 30], ddof=1))
    assert row["vehicles_sd"] == pytest.approx(np.std([10, 14], ddof=1))
    assert row["seeds"] == 2


def test_congestion_ignores_roads_with_few_vehicles() -> None:
    lengths = pd.Series({1: 100.0, 2: 300.0})
    seeds = [make_seed(20, 10), make_seed(36, 10)]
    area = summarise_network(seeds, lengths, 5, 0.7).set_index("minute")
    assert area.loc[360, "congested_share"] == pytest.approx(0.5)
    assert area.loc[360, "speed_kmh"] == pytest.approx(28)
    assert np.isnan(area.loc[375, "congested_share"])
    few = summarise_network(seeds, lengths, 11, 0.7).set_index("minute")
    assert np.isnan(few.loc[360, "congested_share"])


def test_free_flow_leaves_out_unvisited_roads(edges: pd.DataFrame) -> None:
    speeds = calculate_free_flow(edges[edges["minute"] == 360], MATCHES)
    assert speeds.to_dict() == {1: pytest.approx(24)}


def test_time_at_a_stop_is_divided_between_intervals_and_left_out(
    tmp_path: Path, edges: pd.DataFrame
) -> None:
    path = tmp_path / "stops.xml"
    path.write_text(
        '<stops><stopinfo id="1" lane="10_0" started="22480.00" ended="22510.00"/>'
        '<stopinfo id="2" lane="10_0" started="21700.00" ended="21710.00"/></stops>',
        encoding="utf-8",
    )
    stops = read_stops(path, 15)
    assert stops.set_index(["edge", "minute"])["stopped_s"].to_dict() == {
        ("10", 360): 30,
        ("10", 375): 10,
    }
    driving = subtract_stops(edges, stops)
    assert driving["seconds"].tolist() == [70, 50, 0]
    # The distance and the waiting time of others stay.
    assert driving["metres"].tolist() == edges["metres"].tolist()
    assert driving["waiting_s"].tolist() == edges["waiting_s"].tolist()


def test_the_journey_speed_includes_every_stop(tmp_path: Path) -> None:
    path = tmp_path / "test-cars.xml"
    path.write_text(
        '<routes><vehicle id="test_car-600" depart="36000.00" arrival="36360.00" '
        'routeLength="1800.00"/><vehicle id="test_car-610" depart="36600.00" '
        'routeLength="1800.00"/></routes>',
        encoding="utf-8",
    )
    laps = read_test_cars(path)
    # 1.8 km in 6 minutes. The lap that was not finished has no speed.
    assert laps.to_dict("records") == [
        {"minute": 600, "length_m": 1800, "journey_kmh": pytest.approx(18)}
    ]


def test_warnings_name_the_lane_the_reason_and_the_vehicles(tmp_path: Path) -> None:
    path = tmp_path / "sumo.log"
    path.write_text(
        "Warning: Vehicle '0'; junction collision with vehicle '1', lane=':5_3_0', gap=-1.\n"
        "Warning: Vehicle '2'; side collision with vehicle '0', lane='10_0', gap=-1.\n"
        "Warning: Teleporting vehicle '1'; waited too long (yield), lane='10_0', time=1.\n"
        "Warning: Vehicle '1' ends teleporting on edge '20', time=2.\n"
        "Warning: Vehicle 'test_car-600' performs emergency stop at the end of lane '10_1' "
        "because there is no connection to the next edge (decel=-9), time=3.\n",
        encoding="utf-8",
    )
    rows = read_warnings(path, pd.Series(["two_wheeler", "car", "bus"]))
    assert rows.to_numpy().tolist() == [
        ["overlap", "in a junction", "car and two_wheeler", ":5_3_0"],
        ["overlap", "on a road", "bus and two_wheeler", "10_0"],
        ["teleport", "yield", "car", "10_0"],
        ["emergency stop", "lane without the next turn", "car", "10_1"],
    ]
