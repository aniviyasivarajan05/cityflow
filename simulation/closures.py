"""Runs a scenario with and without its closure, on the same trips and seeds."""

import hashlib
import logging
import math
import re
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import cached_property
from itertools import zip_longest
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

import numpy as np
import pandas as pd

from simulation.assumptions import INTERVAL_MINUTES, Assumptions
from simulation.config import SimulationPaths
from simulation.demand import HEAVY, LEAVING_CLASS, write_trips
from simulation.errors import RunCancelledError, SimulationError
from simulation.roadside import write_crossings
from simulation.runner import RunFolder, build_options, count_workers, write_outputs
from simulation.scenarios import (
    ClosedRoads,
    Scenario,
    ScenarioSettings,
    add_centre_trips,
    apply_level,
    check_scenario,
    close_roads,
    describe_isolated,
)
from simulation.state import read_json, write_json
from simulation.sumo import run_program
from simulation.stages import Workflow

logger = logging.getLogger(__name__)

QUEUE_SECONDS = 60
# Drivers who do not know of a closure learn of it on the roads that lead to it, up to this
# distance before it.
NOTICE_M = 150
# The two runs of a seed are not identical before the closure. A vehicle that was on a closed
# road this long before it may be later in the run with the closure.
LATE_SECONDS = 900
# SUMO ends the run if a vehicle can no longer reach its stop or the point that it passes.
CAUGHT = re.compile(r"Vehicle '(\d+)' (?:could not assign stop|is not allowed on any lane of)")
MOST_REPEATS = 10
# Part of the version of every result. Raise it when the method of the comparison changes.
METHOD = 5
NOT_STARTED, NOT_REACHED = "cannot_start", "cannot_reach"


@dataclass(frozen=True)
class CaseFolder(RunFolder):
    """Files of one run with or without a closure."""

    @property
    def journeys(self) -> Path:
        return self.path / "journeys.xml"

    @property
    def routes(self) -> Path:
        return self.path / "routes.xml"

    @property
    def queues(self) -> Path:
        return self.path / "queues.xml"

    @property
    def usual_trips(self) -> Path:
        return self.path / "usual-trips.xml"

    @property
    def usual_routes(self) -> Path:
        return self.path / "usual-routes.xml"

    @property
    def closure(self) -> Path:
        return self.path / "closure.add.xml"


@dataclass(frozen=True)
class Times:
    """Seconds after midnight."""

    begin: int
    window_start: int
    window_end: int
    end: int

    @classmethod
    def of(cls, scenario: Scenario, settings: ScenarioSettings) -> "Times":
        first, last = scenario.window_seconds
        return cls(
            first - 60 * settings.runs["warm_up_minutes"],
            first,
            last,
            last + 60 * settings.runs["clearing_minutes"],
        )


@dataclass
class ScenarioRunner:
    """Prepares and runs the cases of scenarios. Finished baselines are kept and reused."""

    workflow: Workflow
    settings: ScenarioSettings

    @cached_property
    def version(self) -> str:
        """Identifies everything behind a result except the scenario itself."""
        content = f"{self.workflow.version} {self.settings.version} {METHOD}"
        return hashlib.sha256(content.encode()).hexdigest()[:12]

    @property
    def paths(self) -> SimulationPaths:
        return self.workflow.paths

    def get_assumptions(self, level: str) -> Assumptions:
        return apply_level(self.workflow.assumptions, self.settings.get_level(level))

    def get_baseline(self, scenario: Scenario, seed: int) -> CaseFolder:
        window = f"{scenario.window_start}-{scenario.window_end}"
        name = f"{scenario.level}-{window}"
        return CaseFolder(self.paths.scenarios / self.version / "baselines" / name / f"seed-{seed}")

    def get_case(self, key: str, seed: int) -> CaseFolder:
        return CaseFolder(self.paths.scenarios / self.version / "closures" / key / f"seed-{seed}")

    def make_trips(self, scenario: Scenario, seed: int) -> pd.DataFrame:
        """Trips of the whole run. Their numbers are the same in both cases."""
        level = self.settings.get_level(scenario.level)
        workflow, assumptions = self.workflow, self.get_assumptions(scenario.level)
        trips = add_centre_trips(
            workflow.make_trips(seed),
            workflow.matcher,
            workflow.terminals,
            workflow.ring,
            assumptions,
            level,
            seed,
        )
        times = Times.of(scenario, self.settings)
        chosen = trips[trips["depart"].between(times.begin, times.end, inclusive="left")]
        chosen = chosen.reset_index(drop=True)
        rng = np.random.default_rng([seed, 4])
        informed = rng.random(len(chosen)) < assumptions["routes.informed_share"]
        return chosen.assign(informed=informed, route=None)

    def add_usual_routes(
        self,
        folder: CaseFolder,
        trips: pd.DataFrame,
        scenario: Scenario,
        seed: int,
        stop: threading.Event | None,
    ) -> pd.DataFrame:
        """Give drivers who are not informed the route that they always take.

        It is found on empty roads, before any run, so that both runs of a seed start from the
        same input. If SUMO chose the routes in one run only, the runs would differ even
        without a closure.
        """
        assumptions = self.get_assumptions(scenario.level)
        write_trips(trips[~trips["informed"]], assumptions, folder.usual_trips)
        options = [
            *("--net-file", self.paths.net),
            *("--route-files", folder.usual_trips),
            *("--output-file", folder.usual_routes),
            *("--seed", seed),
            *("--weights.random-factor", assumptions["routes.random_factor"]),
            *("--weights.priority-factor", assumptions["routes.main_road_preference"]),
            *("--xml-validation", "never"),
            "--ignore-errors",
            "--no-step-log",
        ]
        log = folder.path / "duarouter.log"
        run_program("duarouter", [str(option) for option in options], log, None, stop)
        found = read_routes(folder.usual_routes)["edges"].to_dict()
        # Without a route, SUMO looks for one at the start and reports the vehicle.
        routes = [found.get(number) for number in trips.index]
        return trips.assign(route=pd.Series(routes, index=trips.index, dtype=object))

    def run_case(
        self,
        folder: CaseFolder,
        trips: pd.DataFrame,
        scenario: Scenario,
        seed: int,
        closure: str,
        stop: threading.Event | None,
        timeout: float | None,
    ) -> None:
        """Run SUMO unless the same input was already simulated."""
        assumptions = self.get_assumptions(scenario.level)
        write_trips(trips, assumptions, folder.trips)
        write_crossings(folder.people, self.workflow.signals, assumptions, seed)
        folder.closure.write_text(closure, encoding="utf-8")
        inputs = (folder.trips, folder.people, folder.closure)
        checksum = hashlib.sha256(b"\0".join(path.read_bytes() for path in inputs)).hexdigest()
        if folder.result.exists() and read_json(folder.result).get("inputs_sha256") == checksum:
            logger.info("%s is already complete", folder.path)
            return
        folder.result.unlink(missing_ok=True)
        options = self.prepare_options(folder, scenario, seed, self.paths.net)
        seconds = run_program("sumo", options, folder.log, timeout, stop)
        write_json(
            folder.result,
            {"seed": seed, "wall_seconds": round(seconds, 1), "inputs_sha256": checksum},
        )

    def prepare_options(
        self, folder: CaseFolder, scenario: Scenario, seed: int, net: Path
    ) -> list[str]:
        """Options of SUMO for a run whose input files are in the folder."""
        times = Times.of(scenario, self.settings)
        write_outputs(folder, times.window_start, INTERVAL_MINUTES * 60)
        assumptions = self.get_assumptions(scenario.level)
        options = build_options(net, folder, assumptions, seed, times.begin, times.end)
        changes = {
            "--additional-files": f"{folder.additional},{folder.people},{folder.closure}",
            "--vehroute-output": folder.routes,
            "--device.vehroute.probability": 1,
        }
        for name, value in changes.items():
            options[options.index(name) + 1] = str(value)
        options += [
            *("--vehroute-output.exit-times", "--vehroute-output.write-unfinished"),
            "--vehroute-output.last-route",
            *("--tripinfo-output", str(folder.journeys)),
            *("--tripinfo-output.write-unfinished", "--tripinfo-output.write-undeparted"),
            *("--queue-output", str(folder.queues)),
            *("--queue-output.period", str(QUEUE_SECONDS)),
            # Routes of uninformed drivers lead over roads that are closed on their way.
            "--ignore-route-errors",
        ]
        return options

    def run_closure(
        self,
        folder: CaseFolder,
        trips: pd.DataFrame,
        scenario: Scenario,
        seed: int,
        closure: str,
        stop: threading.Event | None,
        timeout: float | None,
        routes: Mapping[int, list[str]],
    ) -> None:
        """Run a closure, and repeat it if a vehicle is caught where it cannot turn around.

        Such a vehicle may drive off on its route without the closure, like those that are on
        a closed road when the closure begins.
        """
        trips = trips.copy()
        for _ in range(MOST_REPEATS):
            try:
                return self.run_case(folder, trips, scenario, seed, closure, stop, timeout)
            except SimulationError as error:
                caught = CAUGHT.search(str(error))
                number = int(caught[1]) if caught else None
                if number not in routes or trips.at[number, "leaving"]:
                    raise
                logger.info("Vehicle %s of seed %s may leave the closed roads", number, seed)
                trips.at[number, "leaving"] = True
                trips.at[number, "informed"] = False
                trips.at[number, "route"] = routes[number]
                trips.at[number, "via"] = None
        raise SimulationError(f"More than {MOST_REPEATS} vehicles were caught by the closure")


# Trips during a closure


def read_routes(path: Path) -> pd.DataFrame:
    """Edges of every vehicle that started, with the time at which it left each of them."""
    rows = {}
    for _, item in ET.iterparse(path):
        if item.tag != "vehicle":
            continue
        route = item.find("route")
        if route is None:
            route = item.find("routeDistribution/route[last()]")
        if route is not None and route.attrib.get("edges"):
            times = [float(value) for value in route.attrib.get("exitTimes", "").split()]
            rows[int(item.attrib["id"])] = (route.attrib["edges"].split(), times)
        item.clear()
    return pd.DataFrame.from_dict(rows, orient="index", columns=["edges", "exits"])


def read_stop_times(path: Path) -> dict[tuple[int, str], float]:
    return {
        (int(item.attrib["id"]), item.attrib["lane"].rsplit("_", 1)[0]): float(
            item.attrib["started"]
        )
        for _, item in ET.iterparse(path)
        if item.tag == "stopinfo"
    }


def find_position(journey: Mapping[str, Any] | None, time: float) -> int | None:
    """Index of the edge on which a vehicle was in the baseline, or None if on none."""
    if not journey:
        return None
    for index, left in enumerate(journey["exits"]):
        # The last edge of an unfinished trip has no exit time.
        if left < 0 or left > time:
            return index
    return len(journey["exits"]) if len(journey["exits"]) < len(journey["edges"]) else None


def was_there_before(journey: Mapping[str, Any], roads: Container[str], start: float) -> bool:
    """Whether a vehicle left some roads for good shortly before a time."""
    times = [
        left if left >= 0 else math.inf
        for edge, left in zip_longest(journey["edges"], journey["exits"], fillvalue=-1)
        if edge in roads
    ]
    return bool(times) and start - LATE_SECONDS <= max(times) <= start


def plan_closure(
    trips: pd.DataFrame,
    roads: ClosedRoads,
    scenario: Scenario,
    routes: pd.DataFrame,
    stops: Mapping[tuple[int, str], float],
    notice: Iterable[str] = (),
) -> tuple[pd.DataFrame, pd.Series]:
    """Prepare the same trips for a run with the closure.

    The second result names the trips that are not possible, with the reason:

    - Trips that would start during the closure without a way are left out.
    - Trips on their way that lose their destination end where they are when it closes.

    Vehicles that are on a closed road or right before it at that time may still drive off, and
    so may those that had a stop or an end there just before, in case they are later in this run.
    Drivers who are not informed set out on their usual route, as in the baseline. Bus stops,
    stops at the kerb and the way over the ring are dropped if they are on a closed road and
    the vehicle is on its way during the closure.
    """
    start, end = scenario.closure_seconds
    near = roads.closed | roads.isolated | set(notice)
    known = routes.to_dict("index")
    planned: dict[int, dict[str, Any]] = {}
    reasons: dict[int, str] = {}
    for number, trip in trips.assign(leaving=False).to_dict("index").items():
        group = "heavy" if trip["vehicle"] in HEAVY else "light"
        lost_ends = roads.closed | roads.lost_ends[group]
        lost_starts = roads.closed | roads.lost_starts[group]
        if start <= trip["depart"] < end:
            if trip["origin"] in lost_starts:
                reasons[number] = NOT_STARTED
                continue
            if trip["destination"] in lost_ends:
                reasons[number] = NOT_REACHED
                continue
        journey = known.get(number)
        position = find_position(journey, start) if trip["depart"] < start else None
        if position is not None and journey["edges"][position] in near:
            planned[number] = trip | {
                "leaving": True, "informed": False, "route": journey["edges"], "via": None
            }
            continue
        if journey and trip["depart"] < start:
            stopped = [stop.edge for stop in (*trip["calls"], trip["last_stop"]) if stop]
            aims = {trip["via"], trip["destination"], *stopped} & (lost_ends | lost_starts)
            if aims and was_there_before(journey, near, start):
                planned[number] = trip | {
                    "leaving": True, "informed": False, "route": journey["edges"], "via": None
                }
                continue
        if position is not None and trip["destination"] in lost_ends:
            arrival = journey["exits"][-1] if len(journey["exits"]) == len(journey["edges"]) else -1
            if not 0 <= arrival < start and not arrival >= end:
                reasons[number] = NOT_REACHED
                driven = journey["edges"][: position + 1]
                planned[number] = trip | {
                    "informed": False,
                    "route": driven,
                    "via": None,
                    "calls": [stop for stop in trip["calls"] if stop.edge in driven[:-1]],
                    "last_stop": None,
                }
                continue

        blocked = lost_ends | lost_starts

        def is_closed(
            edge: str | None,
            time: float,
            blocked: frozenset = blocked,
            depart: float = trip["depart"],
        ) -> bool:
            # SUMO plans the whole route on the way, so a road that opens again before the
            # vehicle would arrive there is closed for it as well.
            return edge in blocked and time >= start and depart < end

        trip["calls"] = [
            stop
            for stop in trip["calls"]
            if not is_closed(stop.edge, stops.get((number, stop.edge), trip["depart"]))
        ]
        if (last := trip["last_stop"]) is not None and is_closed(
            last.edge, stops.get((number, last.edge), trip["depart"])
        ):
            trip["last_stop"] = None
        if trip["via"] is not None:
            passed = trip["depart"]
            if journey and trip["via"] in journey["edges"]:
                index = journey["edges"].index(trip["via"])
                passed = journey["exits"][index] if index < len(journey["exits"]) else end - 1
                passed = passed if passed >= 0 else end - 1
            if is_closed(trip["via"], passed):
                trip["via"] = None
        planned[number] = trip
    columns = [*trips.columns, "leaving"]
    # Other types than object would replace None in columns with names of edges.
    rows = pd.DataFrame(
        list(planned.values()), index=list(planned), columns=columns, dtype=object
    )
    return rows, pd.Series(reasons, dtype=object)


def find_notice_edges(workflow: Workflow, roads: ClosedRoads) -> list[str]:
    """Open roads that lead to a closed one, on which drivers learn of the closure.

    They also learn of it before a road that leads only to a closed one, where they could not
    turn around.
    """
    network = workflow.matcher.network
    before: dict[str, list[str]] = {}
    for start, ends in network.connections.items():
        for end in ends:
            before.setdefault(end, []).append(start)
    found: dict[str, float] = {}
    ends = roads.closed | roads.isolated
    waiting = [(name, 0.0) for edge in ends for name in before.get(edge, ())]
    while waiting:
        name, distance = waiting.pop()
        if name not in network.edges or found.get(name, np.inf) <= distance:
            continue
        found[name] = distance
        beyond = distance + network.edges[name].length_m
        if beyond < NOTICE_M:
            waiting += [(other, beyond) for other in before.get(name, ())]
    return sorted(found)


def describe_closure(roads: ClosedRoads, scenario: Scenario, notice: Sequence[str]) -> str:
    """The closure for SUMO.

    Vehicles are not ended here if their destination is closed: SUMO would also end those
    that are only passing when the closure begins. `plan_closure` treats them instead.
    """
    start, end = scenario.closure_seconds
    closed = "".join(
        f'<closingReroute id={quoteattr(edge)} allow="{LEAVING_CLASS}"/>'
        for edge in sorted(roads.closed)
    )
    return (
        f'<additional><rerouter id="closure" edges={quoteattr(" ".join(notice))}>'
        f'<interval begin="{start}" end="{end}">{closed}'
        "</interval></rerouter></additional>\n"
    )


def run_scenario(
    runner: ScenarioRunner,
    scenario: Scenario,
    key: str,
    report: Callable[[int, int, str], None] = lambda done, total, text: None,
    stop: threading.Event | None = None,
    timeout: float | None = None,
) -> tuple[list[pd.DataFrame], list[pd.Series], ClosedRoads]:
    """Run the baseline and the closure for each seed.

    Returns the trips of each seed, those that were not possible, and the closed roads.
    """
    workflow = runner.workflow
    check_scenario(scenario, runner.settings, (s.id for s in workflow.study.segments))
    roads = close_roads(workflow.matcher, scenario.closures)
    share, limit = (
        describe_isolated(workflow.matcher, roads)["share"],
        runner.settings.limits["largest_isolated_share"],
    )
    if share > limit:
        raise SimulationError(
            f"The closure cuts off {share:.0%} of the roads, and at most {limit:.0%} is possible"
        )
    notice = find_notice_edges(workflow, roads)
    closure = describe_closure(roads, scenario, notice)
    seeds = runner.settings.runs["seeds"]
    with ThreadPoolExecutor(count_workers()) as pool:
        trips = list(
            pool.map(
                lambda seed: runner.add_usual_routes(
                    runner.get_baseline(scenario, seed),
                    runner.make_trips(scenario, seed),
                    scenario,
                    seed,
                    stop,
                ),
                seeds,
            )
        )
    impossible: list[pd.Series] = []
    total, done = 2 * len(seeds), 0

    def run_cases(cases: Sequence[tuple[Any, ...]], text: str) -> None:
        nonlocal done
        # A failure or a request to stop also ends the other runs.
        halt = stop or threading.Event()
        with ThreadPoolExecutor(count_workers()) as pool:
            futures = [
                pool.submit(run, folder, rows, scenario, seed, content, halt, timeout, *more)
                for folder, rows, seed, content, run, *more in cases
            ]
            try:
                waiting = set(futures)
                while waiting:
                    # Windows delivers Ctrl+C only between waits that have a limit.
                    finished, waiting = wait(waiting, 1, FIRST_COMPLETED)
                    for future in finished:
                        future.result()
                        done += 1
                        report(done, total, text)
            except BaseException:
                halt.set()
                raise

    report(0, total, "Simulating without the closure")
    empty = "<additional/>\n"
    run_cases(
        [
            (runner.get_baseline(scenario, seed), rows, seed, empty, runner.run_case)
            for seed, rows in zip(seeds, trips, strict=True)
        ],
        "Simulating without the closure",
    )
    if stop is not None and stop.is_set():
        raise RunCancelledError("The scenario was cancelled")
    report(done, total, "Simulating with the closure")
    cases = []
    for seed, rows in zip(seeds, trips, strict=True):
        folder = runner.get_baseline(scenario, seed)
        routes = read_routes(folder.routes)
        planned, reasons = plan_closure(
            rows,
            roads,
            scenario,
            routes,
            read_stop_times(folder.stops),
            notice,
        )
        impossible.append(reasons)
        known = routes["edges"].to_dict()
        case = runner.get_case(key, seed)
        cases.append((case, planned, seed, closure, runner.run_closure, known))
    run_cases(cases, "Simulating with the closure")
    return trips, impossible, roads
