"""Scenarios on the small ring town, which SUMO simulates in seconds."""

import ctypes
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import Engine, text

from simulation.closures import (
    NOT_REACHED,
    NOT_STARTED,
    ScenarioRunner,
    Times,
    find_notice_edges,
    plan_closure,
    run_scenario,
)
from simulation.comparison import (
    FINISHED,
    UNFINISHED,
    WAITING,
    compare_runs,
    describe_difference,
    judge_trips,
    pick_junctions,
    read_journeys,
)
from simulation.errors import RunCancelledError, SimulationError
from simulation.outputs import read_edges
from simulation.processes import CONTINUOUS, SYSTEM_REQUIRED, stay_awake
from simulation.roadside import PathFinder
from simulation.scenarios import (
    Closure,
    Level,
    Scenario,
    ScenarioSettings,
    check_scenario,
    close_roads,
    describe_graph,
    describe_isolated,
    list_examples,
    read_settings,
)
from simulation.stages import Workflow
from simulation.storage import load_results
from simulation.sumo import get_version, run_program
from simulation.twin_storage import COLUMNS, ScenarioStore
from simulation.worker import LOCK_NUMBER, QUEUE_KEY, RUNS_SHARE, WORKER_KEY, Job, Worker
from test_workflow import fill_network

EASTERN_ROAD, RING_PART = 2001, 1000
AROUND_THE_EAST = (Closure(EASTERN_ROAD), Closure(5000), Closure(5001))
SLEEP = ["-c", "import time; time.sleep(60)"]
SCENARIO = Scenario(
    name="Eastern road",
    closures=(Closure(EASTERN_ROAD),),
    closure_start=1035,
    closure_end=1050,
    window_start=1020,
    window_end=1065,
    level="standard",
)


@pytest.fixture(scope="module")
def settings() -> ScenarioSettings:
    known = read_settings()
    return replace(
        known,
        limits={**known.limits, "largest_isolated_share": 0.3},
        runs={**known.runs, "seeds": [1, 2], "warm_up_minutes": 5, "clearing_minutes": 5},
        levels={
            "standard": Level("standard", "Standard", "", 0),
            "busy_centre": Level("busy_centre", "Busy centre", "", 300),
        },
        examples=(
            {
                "name": "Example: ring",
                "closed_street": "Swaraj Round",
                "closure_start": "17:00",
                "closure_end": "18:00",
                "window_start": "17:00",
                "window_end": "18:00",
            },
        ),
    )


@pytest.fixture(scope="module")
def runner(workflow: Workflow, settings: ScenarioSettings) -> ScenarioRunner:
    return ScenarioRunner(workflow, settings)


@pytest.fixture(scope="module")
def finished(runner: ScenarioRunner) -> tuple:
    """Trips, impossible trips, closed roads, results and rows of a real comparison."""
    trips, impossible, roads = run_scenario(runner, SCENARIO, "test")
    return (
        trips,
        impossible,
        roads,
        *compare_runs(runner, SCENARIO, "test", trips, impossible, roads),
    )


# Definitions


def test_the_settings_offer_two_levels_and_two_examples() -> None:
    known = read_settings()
    assert list(known.levels) == ["standard", "busy_centre"]
    assert known.levels["standard"].centre_trips == 0
    assert known.levels["busy_centre"].centre_trips > 0
    assert len(known.runs["seeds"]) >= 3
    assert len(known.examples) == 2
    assert all(example["name"].startswith("Example: ") for example in known.examples)


def test_examples_exist_at_every_level(runner: ScenarioRunner) -> None:
    examples = list_examples(runner.settings, runner.workflow.matcher)
    assert [scenario.level for scenario in examples] == ["standard", "busy_centre"]
    assert [closure.segment_id for closure in examples[0].closures] == [1000, 1001, 1002, 1003]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"closures": ()}, "roads can be closed"),
        ({"closures": (Closure(1), Closure(1))}, "closed twice"),
        ({"closures": (Closure(999),)}, "not part of the simulation"),
        ({"closures": (Closure(EASTERN_ROAD, "sideways"),)}, "direction is unknown"),
        ({"closure_end": 1080}, "within the time window"),
        ({"closure_start": 1037}, "steps of 15 minutes"),
        ({"window_end": 1200}, "too short or too long"),
        ({"window_start": 300, "window_end": 360}, "outside the simulated day"),
    ],
)
def test_wrong_scenarios_are_refused(
    runner: ScenarioRunner, change: dict[str, Any], problem: str
) -> None:
    known = [segment.id for segment in runner.workflow.study.segments]
    check_scenario(SCENARIO, runner.settings, known)
    with pytest.raises(SimulationError, match=problem):
        check_scenario(replace(SCENARIO, **change), runner.settings, known)


def test_an_unknown_level_is_refused(runner: ScenarioRunner) -> None:
    with pytest.raises(SimulationError, match="demand level"):
        check_scenario(replace(SCENARIO, level="calm"), runner.settings, [EASTERN_ROAD])


def test_the_version_changes_with_the_demand_but_not_with_a_label(
    settings: ScenarioSettings,
) -> None:
    level = settings.levels["busy_centre"]

    def get_version(**values: Any) -> str:
        changed = {**settings.levels, "busy_centre": replace(level, **values)}
        return replace(settings, levels=changed).version

    assert get_version(label="Other") == settings.version
    assert get_version(centre_trips=400) != settings.version


# Closed roads


def test_one_direction_can_be_closed(runner: ScenarioRunner) -> None:
    matcher = runner.workflow.matcher
    both = close_roads(matcher, [Closure(EASTERN_ROAD)]).closed
    forward = close_roads(matcher, [Closure(EASTERN_ROAD, "forward")]).closed
    assert forward < both
    assert not any(matcher.matches[edge].backward for edge in forward)


def test_a_one_way_road_has_no_other_direction(runner: ScenarioRunner) -> None:
    matcher = runner.workflow.matcher
    with pytest.raises(SimulationError, match="direction"):
        close_roads(matcher, [Closure(RING_PART, "backward")])


def test_isolated_roads_are_named(runner: ScenarioRunner) -> None:
    matcher = runner.workflow.matcher
    assert describe_isolated(matcher, close_roads(matcher, [Closure(EASTERN_ROAD)])) == {
        "segments": [],
        "length_m": 0,
        "share": 0.0,
    }
    # These are all roads that lead to the outer part of the eastern road.
    result = describe_isolated(matcher, close_roads(matcher, AROUND_THE_EAST))
    assert result["segments"] == [4001]
    assert 0.05 < result["share"] < 0.2


def test_a_closure_that_isolates_too_much_does_not_run(runner: ScenarioRunner) -> None:
    limits = {**runner.settings.limits, "largest_isolated_share": 0.05}
    strict = ScenarioRunner(runner.workflow, replace(runner.settings, limits=limits))
    with pytest.raises(SimulationError, match="cuts off"):
        run_scenario(strict, replace(SCENARIO, closures=AROUND_THE_EAST), "isolated")


def test_the_graph_holds_every_direction(runner: ScenarioRunner) -> None:
    graph = describe_graph(runner.workflow.matcher)
    arcs = {(segment, backward) for segment, backward, _ in graph["arcs"]}
    assert {(EASTERN_ROAD, 0), (EASTERN_ROAD, 1), (RING_PART, 0)} <= arcs
    assert (RING_PART, 1) not in arcs
    assert all(0 <= n < len(graph["arcs"]) for link in graph["links"] for n in link)


# Demand


def test_the_busy_centre_adds_trips_over_the_ring(runner: ScenarioRunner) -> None:
    standard = runner.make_trips(SCENARIO, 1)
    busy = runner.make_trips(replace(SCENARIO, level="busy_centre"), 1)
    added = busy[busy["via"].notna()]
    assert standard["via"].isna().all()
    assert len(added) == len(busy) - len(standard) > 0
    assert set(added["via"]) <= set(runner.workflow.ring)
    kept = busy[busy["via"].isna()]
    assert kept["depart"].tolist() == standard["depart"].tolist()
    assert kept["origin"].tolist() == standard["origin"].tolist()


def test_the_same_seed_gives_the_same_drivers(runner: ScenarioRunner) -> None:
    first, second = (runner.make_trips(SCENARIO, 1) for _ in range(2))
    pd.testing.assert_frame_equal(first, second)
    assert 0 < first["informed"].mean() < 1


# Trips with the closure


def test_both_runs_get_the_same_trips(finished: tuple, runner: ScenarioRunner) -> None:
    trips, impossible, *_ = finished
    for seed, rows, reasons in zip((1, 2), trips, impossible, strict=True):
        before = set(read_journeys(runner.get_baseline(SCENARIO, seed).journeys).index)
        after = set(read_journeys(runner.get_case("test", seed).journeys).index)
        assert before == set(rows.index)
        assert after <= before
        # Every trip that is missing with the closure has a reason.
        assert before - after <= set(reasons.index)


def test_uninformed_drivers_set_out_on_the_same_route(
    finished: tuple, runner: ScenarioRunner
) -> None:
    """Without this, the runs would differ even without a closure."""
    trips = finished[0][0]
    usual = trips[~trips["informed"]]
    assert usual["route"].notna().all()
    assert trips.loc[trips["informed"], "route"].isna().all()
    before = runner.get_baseline(SCENARIO, 1).trips.read_text(encoding="utf-8").splitlines()
    after = set(runner.get_case("test", 1).trips.read_text(encoding="utf-8").splitlines())
    late = [n for n in usual.index if usual.at[n, "depart"] >= SCENARIO.closure_end * 60]
    lines = [line for line in before if any(line.startswith(f'<vehicle id="{n}" ') for n in late)]
    assert len(lines) == len(late) > 0
    assert set(lines) <= after


def test_trips_without_a_way_are_counted(finished: tuple, runner: ScenarioRunner) -> None:
    trips, impossible, roads, *_ = finished
    start, end = SCENARIO.closure_seconds
    for rows, reasons in zip(trips, impossible, strict=True):
        during = rows[rows["depart"].between(start, end, inclusive="left")]
        lost = during[during["origin"].isin(roads.closed)]
        assert set(reasons[lost.index]) <= {NOT_STARTED}
        assert set(reasons) <= {NOT_STARTED, NOT_REACHED}


def make_trip(**values: Any) -> dict[str, Any]:
    return {
        "depart": 100.0,
        "vehicle": "car",
        "origin": "a",
        "destination": "d",
        "first_stop": None,
        "last_stop": None,
        "calls": [],
        "via": None,
        "informed": False,
        "route": None,
    } | values


def test_a_closure_treats_drivers_by_place_and_knowledge() -> None:
    roads = SimpleNamespace(
        closed=frozenset({"c"}),
        isolated=frozenset(),
        lost_starts={"light": frozenset({"c"}), "heavy": frozenset({"c"})},
        lost_ends={"light": frozenset({"c"}), "heavy": frozenset({"c"})},
    )
    scenario = replace(SCENARIO, closure_start=1035, closure_end=1050)
    start = 1035 * 60
    trips = pd.DataFrame(
        [
            make_trip(depart=start + 10.0, route=["a", "b", "c", "d"]),  # 0 not informed
            make_trip(depart=start + 10.0, informed=True),  # 1 informed
            make_trip(depart=start + 10.0, origin="c"),  # 2 cannot start
            make_trip(depart=start + 10.0, destination="c"),  # 3 cannot arrive
            make_trip(depart=start - 50.0),  # 4 on the closed road when it closes
            make_trip(depart=start - 50.0, destination="c"),  # 5 on the way to it
            make_trip(depart=start - 900.0, destination="c"),  # 6 arrived before
            make_trip(depart=start + 900.0, destination="c"),  # 7 after the closure
            make_trip(depart=start - 900.0, via="c", informed=True),  # 8 passed just before
            make_trip(depart=start - 2000.0, via="c", informed=True),  # 9 passed long before
            make_trip(depart=start + 800.0, via="c", informed=True),  # 10 passes after it
            make_trip(depart=start + 950.0, via="c", informed=True),  # 11 starts after it
        ]
    )
    way = ["a", "b", "c", "d"]
    routes = pd.DataFrame.from_dict(
        {
            0: (way, [start + 20, start + 30, start + 40, start + 50]),
            4: (way, [start - 40, start - 30, start + 10, start + 20]),
            5: (["a", "b", "c"], [start - 40, start + 10, start + 20]),
            6: (["a", "b", "c"], [start - 800, start - 700, start - 600]),
            8: (way, [start - 800, start - 700, start - 60, start + 50]),
            9: (way, [start - 1900, start - 1800, start - 1700, start + 50]),
            10: (way, [start + 850, start + 890, start + 950, start + 980]),
            11: (way, [start + 960, start + 970, start + 980, start + 990]),
        },
        orient="index",
        columns=["edges", "exits"],
    )
    planned, reasons = plan_closure(trips, roads, scenario, routes, {})
    assert reasons.to_dict() == {2: NOT_STARTED, 3: NOT_REACHED, 5: NOT_REACHED}
    assert set(planned.index) == {0, 1, 4, 5, 6, 7, 8, 9, 10, 11}
    assert planned.at[0, "route"] == way  # Sets out on the usual route
    assert planned.at[1, "route"] is None  # Looks for a way at the start
    assert planned["leaving"].to_dict()[4] and not planned["leaving"].to_dict()[0]
    assert planned.at[5, "route"] == ["a", "b"]  # Ends where it was
    assert planned.at[6, "leaving"]  # May still arrive if it is later in this run
    assert not planned.at[7, "leaving"]
    assert planned.at[8, "leaving"] and planned.at[8, "route"] == way
    assert not planned.at[9, "leaving"] and planned.at[9, "via"] == "c"
    # The way is planned at the start, when the road is still closed.
    assert planned.at[10, "via"] is None and planned.at[11, "via"] == "c"


def test_drivers_learn_of_the_closure_before_a_dead_end() -> None:
    network = SimpleNamespace(
        connections={"a": ["b", "x"], "b": ["c"], "c": ["d"]},
        edges={name: SimpleNamespace(length_m=200.0) for name in "abcdx"},
    )
    workflow = SimpleNamespace(matcher=SimpleNamespace(network=network))
    open_end = SimpleNamespace(closed=frozenset({"c"}), isolated=frozenset())
    assert find_notice_edges(workflow, open_end) == ["b"]
    dead_end = SimpleNamespace(closed=frozenset({"c"}), isolated=frozenset({"b"}))
    assert find_notice_edges(workflow, dead_end) == ["a", "b"]


@pytest.mark.parametrize(
    "message",
    ["could not assign stop 'x' after rerouting", "is not allowed on any lane of via edge 'c'"],
)
def test_a_caught_vehicle_may_leave(
    runner: ScenarioRunner, monkeypatch: pytest.MonkeyPatch, message: str
) -> None:
    trips = pd.DataFrame([make_trip(leaving=False), make_trip(leaving=False)], dtype=object)
    seen = []

    def run_case(self: ScenarioRunner, folder: Any, rows: pd.DataFrame, *others: Any) -> None:
        seen.append(rows["leaving"].tolist())
        if not rows.at[1, "leaving"]:
            raise SimulationError(f"Error: Vehicle '1' {message}")

    monkeypatch.setattr(ScenarioRunner, "run_case", run_case)
    rest = (SCENARIO, 1, "", None, None)
    runner.run_closure(None, trips, *rest, {1: ["a", "d"]})
    assert seen == [[False, False], [False, True]]
    assert not trips["leaving"].any()
    with pytest.raises(SimulationError, match="Vehicle '1'"):
        runner.run_closure(None, trips, *rest, {})


def test_closed_roads_have_no_through_traffic(finished: tuple, runner: ScenarioRunner) -> None:
    """After the last vehicles have left, nobody drives on the closed road."""
    roads = finished[2]
    for seed in (1, 2):
        edges = read_edges(runner.get_case("test", seed).edges)
        inside = edges[edges["edge"].isin(roads.closed) & (edges["minute"] == 1035)]
        usual = read_edges(runner.get_baseline(SCENARIO, seed).edges)
        usual = usual[usual["edge"].isin(roads.closed) & (usual["minute"] == 1035)]
        assert inside["vehicles"].sum() <= 0.2 * usual["vehicles"].sum()


# Comparison


def test_the_outcomes_add_up_to_all_trips(finished: tuple) -> None:
    results = finished[3]
    figures = results["figures"]
    for side in ("before", "after"):
        total = sum(row[side]["mean"] for row in figures["outcomes"].values())
        assert total == pytest.approx(figures["trips"][side]["mean"], abs=0.3)
        open_trips = total - figures["outcomes"][FINISHED][side]["mean"]
        assert figures["not_completed"][side]["mean"] == pytest.approx(open_trips, abs=0.3)
    assert figures["trips"]["change"] == {"mean": 0, "sd": 0}
    lost = figures["outcomes"][NOT_STARTED], figures["outcomes"][NOT_REACHED]
    assert all(row["before"]["mean"] == 0 for row in lost)
    json.dumps(results, allow_nan=False)


def test_the_closed_road_loses_its_traffic(finished: tuple) -> None:
    results, segments = finished[3:]
    row = segments.set_index("segment_id").loc[EASTERN_ROAD]
    assert row["vehicles_after"] < row["vehicles_before"]
    assert EASTERN_ROAD not in results["lost"]
    assert [seed["seed"] for seed in results["seeds"]] == [1, 2]


def test_unfinished_trips_are_judged() -> None:
    trips = pd.DataFrame({"depart": 0.0, "vehicle": "car", "destination": "z"}, index=range(6))
    columns = ["entered", "arrived", "last_edge", "wait_s", "drive_s", "loss_s", "distance_m"]
    journeys = pd.DataFrame(
        [
            (True, True, "z", 1.0, 60.0, 10.0, 500.0),
            (True, False, "", 0.0, 90.0, 60.0, 200.0),
            (False, False, "", 40.0, 0.0, 0.0, 0.0),
            (True, True, "b", 0.0, 20.0, 5.0, 100.0),
        ],
        columns=columns,
    )
    result = judge_trips(trips, journeys, {4: NOT_STARTED})
    assert result["outcome"].tolist() == [
        FINISHED,
        UNFINISHED,
        WAITING,
        NOT_REACHED,
        NOT_STARTED,
        WAITING,  # SUMO did not report it
    ]
    assert result.at[0, "travel_s"] == 61
    assert result.at[0, "delay_s"] == 11


def test_a_difference_must_exceed_the_variation() -> None:
    clear = describe_difference([10, 20, 30], [15, 25.5, 34.5])
    assert clear["change"] == {"mean": 5.0, "sd": 0.5}
    assert clear["clear"] is True
    noise = describe_difference([10, 20, 30], [18, 19, 35])
    assert noise["change"]["mean"] == 4.0
    assert noise["clear"] is False
    assert describe_difference([1, 1, 1], [1, 1, 1])["clear"] is False
    # Without a repetition nothing can be said about the variation.
    assert describe_difference([1], [9]) == {
        "before": {"mean": 1.0, "sd": None},
        "after": {"mean": 9.0, "sd": None},
        "change": {"mean": 8.0, "sd": None},
        "clear": False,
        "seeds": 1,
    }


def test_clear_queues_are_listed_before_uncertain_ones() -> None:
    def create(number: int, metres: float, clear: bool) -> dict[str, Any]:
        return {"junction_id": number, "change": {"mean": metres, "sd": 1.0}, "clear": clear}

    uncertain = [create(number, 100.0 + number, False) for number in range(12)]
    others = [create(20, 3.0, True), create(21, 5.0, True), create(22, 0.4, True)]
    listed = [row["junction_id"] for row in pick_junctions([*uncertain, *others])]
    # Ten larger uncertain increases do not push out the clear ones.
    assert listed == [21, 20, *range(11, 1, -1)]
    assert pick_junctions([create(1, -4.0, True)]) == []


def test_a_finished_baseline_is_used_again(
    finished: tuple, runner: ScenarioRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = []

    def note(name: str, arguments: list[str], *others: Any) -> float:
        if name == "duarouter":
            return run_program(name, arguments, *others)
        started.append(arguments[arguments.index("--route-files") + 1])
        raise SimulationError("stop here")

    monkeypatch.setattr("simulation.closures.run_program", note)
    with pytest.raises(SimulationError, match="stop here"):
        run_scenario(runner, SCENARIO, "again")
    assert started and all("closures" in path for path in started)


# Programs


def test_a_program_ends_on_request(tmp_path: Path) -> None:
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    started = time.monotonic()
    with pytest.raises(RunCancelledError):
        run_program(sys.executable, SLEEP, tmp_path / "log", None, stop)
    assert time.monotonic() - started < 10


def test_a_program_has_a_time_limit(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="longer than"):
        run_program(sys.executable, SLEEP, tmp_path / "log", 0.2)


@pytest.mark.skipif(sys.platform != "win32", reason="The request belongs to Windows")
def test_the_computer_stays_awake_only_during_a_run() -> None:
    def read_state() -> int:
        kernel = ctypes.WinDLL("kernel32")
        kernel.SetThreadExecutionState.restype = ctypes.c_uint32
        # Returns the state before the call.
        return kernel.SetThreadExecutionState(ctypes.c_uint32(CONTINUOUS))

    with stay_awake():
        assert read_state() & SYSTEM_REQUIRED
    assert not read_state() & SYSTEM_REQUIRED


@pytest.mark.skipif(sys.platform != "win32", reason="Job objects belong to Windows")
def test_programs_end_with_their_parent(tmp_path: Path) -> None:
    code = (
        "import subprocess, sys, time\n"
        "from simulation.processes import bind_to_this_process\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "bind_to_this_process(child)\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    root = Path(__file__).resolve().parents[2]
    parent = subprocess.Popen(
        [sys.executable, "-c", code], cwd=root, stdout=subprocess.PIPE, text=True
    )
    child = int(parent.stdout.readline())
    parent.kill()
    parent.wait()
    for _ in range(50):
        listed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {child}", "/NH"], capture_output=True, text=True
        ).stdout
        if str(child) not in listed:
            return
        time.sleep(0.1)
    pytest.fail("The program outlived its parent")


# Queue and worker


class MemoryQueue:
    """The few commands of Redis that the worker needs."""

    def __init__(self) -> None:
        self.entries: list[str] = []
        self.values: dict[str, str] = {}

    def rpush(self, key: str, *values: str) -> None:
        assert key == QUEUE_KEY
        self.entries += values

    def blpop(self, keys: list[str], timeout: int) -> tuple[str, str] | None:
        return (keys[0], self.entries.pop(0)) if self.entries else None

    def set(self, key: str, value: str, ex: int) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)
        if key == QUEUE_KEY:
            self.entries.clear()


@pytest.fixture
def store(engine: Engine, runner: ScenarioRunner) -> ScenarioStore:
    fill_network(engine, runner.workflow)
    store = ScenarioStore(engine)
    store.save_settings(runner)
    return store


@pytest.fixture
def make_worker(store: ScenarioStore, runner: ScenarioRunner) -> Callable[..., Worker]:
    segments = pd.DataFrame(
        [
            {
                "segment_id": EASTERN_ROAD,
                "vehicles_before": 9.0,
                "vehicles_after": 1.0,
                "vehicles_change_sd": 0.5,
                "vehicles_clear": True,
                "speed_kmh_before": 20.0,
                "speed_kmh_after": None,
                "standing_before": 1.0,
                "standing_after": 0.0,
                "standing_change_sd": 0.1,
                "standing_clear": True,
            }
        ]
    )

    def make(
        run: Callable[..., Any] = lambda *arguments: ([], [], None), **values: Any
    ) -> Worker:
        return Worker(
            values.pop("runner", runner),
            store,
            MemoryQueue(),
            beat_seconds=0.05,
            run=run,
            compare=lambda *arguments: ({"figures": {}}, segments),
        )

    return make


def add(store: ScenarioStore, version: str, **values: Any) -> str:
    content = asdict(SCENARIO) | values
    content["closures"] = json.dumps(content["closures"])
    names = ", ".join(COLUMNS)
    places = ", ".join(f"%({name})s" for name in COLUMNS)
    rows = store.execute(
        f"INSERT INTO simulation.scenarios (network_id, version, {names}) "
        f"SELECT id, %(version)s, {places} FROM network.networks RETURNING id::text",
        content | {"version": version},
    )
    return rows[0][0]


def read(store: ScenarioStore, number: str, *names: str) -> tuple:
    return store.execute(
        f"SELECT {', '.join(names)} FROM simulation.scenarios WHERE id = %(id)s", {"id": number}
    )[0]


def request_cancel(store: ScenarioStore, number: str) -> None:
    store.execute(
        "UPDATE simulation.scenarios SET cancel_requested = true WHERE id = %(id)s",
        {"id": number},
    )


def test_settings_and_examples_are_stored_once(
    store: ScenarioStore, runner: ScenarioRunner
) -> None:
    assert store.save_settings(runner) == 0
    settings = store.execute("SELECT settings FROM simulation.twin_settings")[0][0]
    assert settings["program"] == f"Eclipse SUMO {get_version()}"
    assert store.add_examples(runner) == 2
    assert store.add_examples(runner) == 0
    assert len(store.list_queued()) == 2


def test_a_queued_scenario_is_finished_and_stored(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    number = add(store, runner.version)
    seen = []

    def run(runner: ScenarioRunner, scenario: Scenario, key: str, report: Any, stop: Any) -> tuple:
        seen.append((scenario, key, *read(store, number, "state", "attempts")))
        return [], [], None

    worker = make_worker(run)
    worker.recover()
    assert worker.work_once(0) is True
    assert seen == [(SCENARIO, number, "running", 1)]
    assert read(store, number, "state", "progress", "results", "error") == (
        "finished",
        1.0,
        {"figures": {}},
        None,
    )
    with store.engine.connect() as connection:
        rows = connection.execute(text("SELECT * FROM simulation.scenario_segments")).all()
    assert len(rows) == 1
    assert worker.work_once(0) is False


def test_a_new_result_replaces_the_one_of_earlier_roads(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    earlier = add(store, "older")
    store.execute(
        "UPDATE simulation.scenarios SET state = 'finished', results = '{}' WHERE id = %(id)s",
        {"id": earlier},
    )
    other = add(store, "older", closures=[asdict(Closure(2002))])
    number = add(store, runner.version)
    count = "SELECT id::text FROM simulation.scenarios ORDER BY created_at, id"

    def fail(*arguments: Any) -> tuple:
        raise SimulationError("SUMO stopped")

    # Without a new result, the earlier one stays and is marked as outdated by its version.
    failed = add(store, runner.version, window_end=SCENARIO.window_end + 15)
    make_worker(fail).handle(failed)
    assert {row[0] for row in store.execute(count)} == {earlier, other, number, failed}
    make_worker().handle(number)
    assert {row[0] for row in store.execute(count)} == {other, number, failed}


def test_replaced_roads_stop_the_worker_from_mixing_results(
    store: ScenarioStore,
    runner: ScenarioRunner,
    make_worker: Callable[..., Worker],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    number = add(store, runner.version)
    monkeypatch.setattr(type(runner.workflow), "read_version", lambda self: "replaced")
    make_worker(lambda *arguments: pytest.fail("must not run")).handle(number)
    state, error = read(store, number, "state", "error")
    assert state == "failed"
    assert "Restart the worker" in error


def test_the_digital_twin_needs_the_weekday_with_the_same_roads(
    store: ScenarioStore, runner: ScenarioRunner
) -> None:
    with pytest.raises(SimulationError, match="simulation run"):
        store.check_weekday(runner)
    load_results(runner.workflow.paths, store.engine)
    store.check_weekday(runner)
    store.execute("UPDATE simulation.runs SET version = 'older'")
    with pytest.raises(SimulationError, match="other roads"):
        store.check_weekday(runner)


def test_an_error_is_stored_and_the_worker_goes_on(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    def fail(*arguments: Any) -> tuple:
        raise SimulationError("SUMO stopped")

    def crash(*arguments: Any) -> tuple:
        raise ZeroDivisionError

    for run, message in ((fail, "SUMO stopped"), (crash, "An unexpected error")):
        number = add(store, runner.version)
        make_worker(run).handle(number)
        state, error = read(store, number, "state", "error")
        assert state == "failed"
        assert error.startswith(message)


def test_scenarios_of_other_settings_are_not_run(
    store: ScenarioStore, make_worker: Callable[..., Worker]
) -> None:
    number = add(store, "older")
    make_worker(lambda *arguments: pytest.fail("must not run")).handle(number)
    assert read(store, number, "state")[0] == "failed"


def wait_for_stop(*arguments: Any) -> tuple:
    if not arguments[-1].wait(20):
        pytest.fail("The worker did not stop the runs")
    raise RunCancelledError("stopped")


def handle_watched(worker: Worker, number: str) -> None:
    watcher = threading.Thread(target=worker.watch, daemon=True)
    watcher.start()
    try:
        worker.handle(number)
    finally:
        worker.closing.set()
        watcher.join(5)


def test_a_running_scenario_can_be_cancelled(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    number = add(store, runner.version)
    worker = make_worker(wait_for_stop)
    threading.Timer(0.3, request_cancel, (store, number)).start()
    handle_watched(worker, number)
    assert read(store, number, "state", "results") == ("cancelled", None)
    assert WORKER_KEY in worker.queue.values


def test_a_cancelled_scenario_in_the_queue_is_skipped(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    number = add(store, runner.version)
    store.execute("UPDATE simulation.scenarios SET state = 'cancelled'")
    make_worker(lambda *arguments: pytest.fail("must not run")).handle(number)
    assert read(store, number, "state")[0] == "cancelled"


def test_a_scenario_ends_at_the_time_limit(
    store: ScenarioStore,
    runner: ScenarioRunner,
    make_worker: Callable[..., Worker],
) -> None:
    runs = {**runner.settings.runs, "time_limit_minutes": 0}
    limited = ScenarioRunner(runner.workflow, replace(runner.settings, runs=runs))
    number = add(store, limited.version)
    handle_watched(make_worker(wait_for_stop, runner=limited), number)
    state, error = read(store, number, "state", "error")
    assert state == "failed"
    assert "took longer than" in error


def test_a_restarted_worker_recovers_interrupted_scenarios(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    interrupted = add(store, runner.version)
    waiting = add(store, runner.version, name="Waiting", closures=[asdict(Closure(2002))])
    unwanted = add(store, runner.version, name="Unwanted", closures=[asdict(Closure(2003))])
    for number in (interrupted, unwanted):
        assert store.claim(number) is not None
    request_cancel(store, unwanted)

    # Redis may have been emptied as well.
    worker = make_worker()
    worker.recover()
    assert read(store, unwanted, "state")[0] == "cancelled"
    assert read(store, interrupted, "state", "progress") == ("queued", 0.0)
    assert worker.queue.entries == [interrupted, waiting]

    # A scenario that ends the worker again and again must not block the others.
    assert store.claim(interrupted) is not None
    worker.recover()
    state, error = read(store, interrupted, "state", "error")
    assert state == "failed"
    assert "ended repeatedly" in error


def test_stopping_the_worker_keeps_the_scenario(
    store: ScenarioStore, runner: ScenarioRunner, make_worker: Callable[..., Worker]
) -> None:
    number = add(store, runner.version)

    def interrupt(*arguments: Any) -> tuple:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        make_worker(interrupt).handle(number)
    assert read(store, number, "state", "attempts") == ("queued", 0)


def test_only_one_worker_runs(store: ScenarioStore, make_worker: Callable[..., Worker]) -> None:
    with store.engine.connect() as connection:
        connection.execute(text("SELECT pg_advisory_lock(:n)"), {"n": LOCK_NUMBER})
        with pytest.raises(SimulationError, match="already running"):
            make_worker().run()


def test_the_progress_follows_the_runs(
    finished: tuple, runner: ScenarioRunner
) -> None:
    job = Job("test", runner, SCENARIO)
    assert job.measure_progress() == pytest.approx(RUNS_SHARE)
    times = Times.of(SCENARIO, runner.settings)
    folder = runner.get_case("partial", 1)
    folder.path.mkdir(parents=True)
    middle = (times.begin + times.end) / 2
    folder.steps.write_text(f'<summary>\n    <step time="{middle:.2f}" loaded="1"/>\n')
    # Two finished baselines, one closure at the half and one that has not started
    assert Job("partial", runner, SCENARIO).measure_progress() == pytest.approx(
        RUNS_SHARE * 2.5 / 4
    )


def test_a_closure_runs_at_the_busy_level(runner: ScenarioRunner) -> None:
    short = replace(SCENARIO, level="busy_centre", window_end=1050)
    trips, impossible, roads = run_scenario(runner, short, "busy")
    results, _ = compare_runs(runner, short, "busy", trips, impossible, roads)
    assert results["figures"]["trips"]["before"]["mean"] > 0
    planned = runner.get_case("busy", 1).trips.read_text(encoding="utf-8")
    assert ' via="' in planned
    assert "nan" not in planned


def test_a_way_over_the_ring_exists_for_heavy_vehicles(runner: ScenarioRunner) -> None:
    finder = PathFinder(runner.workflow.matcher, "bus")
    assert set(runner.workflow.ring) <= set(finder.number)
