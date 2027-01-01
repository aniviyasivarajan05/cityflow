"""Compares signal plans: tunes them on some seeds and compares them on others."""

import dataclasses
import hashlib
import logging
import math
import pickle
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import pandas as pd

from data_pipeline.config import PROJECT_ROOT
from simulation.closures import CaseFolder, ScenarioRunner, Times
from simulation.comparison import (
    CaseResult,
    compare_figures,
    compare_junctions,
    compare_segments,
    describe_difference,
    list_roads,
    pick_roads,
    read_case,
)
from simulation.demand import write_trips
from simulation.errors import SimulationError
from simulation.outputs import read_edges
from simulation.roadside import write_crossings
from simulation.runner import count_workers
from simulation.scenarios import Level, Scenario, read_settings
from simulation.signal_plans import (
    ACTUATED,
    DEFAULT,
    FIXED,
    MAX_PRESSURE,
    NEED_DETECTORS,
    ApproachVolume,
    SignalPlan,
    build_plans,
)
from simulation.signal_run import JOB, MEASURED, SignalJob
from simulation.signals import (
    HYPOTHETICAL,
    MAPPED,
    Rules,
    SignalJunction,
    SignalNetwork,
    SignalSettings,
    list_inventory,
    name_roads,
    read_signal_settings,
)
from simulation.stages import Workflow
from simulation.state import read_json, write_json
from simulation.sumo import get_version, run_command, run_program

logger = logging.getLogger(__name__)

# Part of the version of every result. Raise it when the method changes.
METHOD = 1
REFERENCE = "reference"
# The plans change at the mapped signals only, or signals are added at the other junctions
# only. So the effect of a new signal is not mixed with that of a new plan.
SCOPES = (MAPPED, HYPOTHETICAL)
COMPARED = (FIXED, ACTUATED, MAX_PRESSURE)
SHORT_EDGE_M = 15
APPROACH_VALUES = {
    "wait_s": 1,
    "longest_wait_s": 0,
    "queue": 2,
    "longest_queue": 1,
    "stops": 2,
    "vehicles": 1,
}


@dataclass(frozen=True)
class RunKey:
    """One simulation. `variant` names what differs from the other runs of the case."""

    stage: str
    case: str
    variant: str
    seed: int

    def __str__(self) -> str:
        return f"{self.stage}/{self.case}/{self.variant}/seed-{self.seed}"


Plans = dict[str, SignalPlan]


class SignalStudy:
    def __init__(
        self, workflow: Workflow, settings: SignalSettings | None = None
    ) -> None:
        self.workflow = workflow
        self.settings = settings or read_signal_settings()
        twin = read_settings()
        standard = twin.get_level("standard")
        levels = {
            case.key: Level(
                case.key, case.label, case.description, case.centre_trips, dict(standard.change)
            )
            for case in self.settings.cases
        }
        runs = {n: self.settings.runs[n] for n in ("warm_up_minutes", "clearing_minutes")}
        self.runner = ScenarioRunner(
            workflow,
            dataclasses.replace(
                twin, levels=levels, runs=runs | {"seeds": self.settings.runs["comparison_seeds"]}
            ),
        )
        self.scenarios = {
            case.key: Scenario(case.label, (), *case.window, *case.window, level=case.key)
            for case in self.settings.cases
        }
        self.trips: dict[tuple[str, int], pd.DataFrame] = {}
        self.lock = threading.Lock()

    @cached_property
    def version(self) -> str:
        """Identifies the roads, the assumptions, the settings and the method of a result."""
        content = f"{self.workflow.version} {self.settings.version} {METHOD}"
        return hashlib.sha256(content.encode()).hexdigest()[:12]

    @property
    def folder(self) -> Path:
        return self.workflow.paths.signals / self.version

    @property
    def results(self) -> Path:
        return self.folder / "results.json"

    @property
    def rules(self) -> Rules:
        return Rules.of(self.settings)

    # Network and junctions

    @cached_property
    def net(self) -> Path:
        """The roads with signals at the hypothetical junctions. The other roads are the same."""
        path = self.folder / "with-signals.net.xml"
        if not path.exists():
            added = [j.signal for j in self.settings.junctions if j.kind == HYPOTHETICAL]
            partial = path.with_name("partial.net.xml")
            options = [
                *("--sumo-net-file", self.workflow.paths.net),
                "--output.original-names",
                *("--output-file", partial),
            ]
            if added:
                options += ["--tls.set", ",".join(added)]
            run_program("netconvert", options, self.folder / "netconvert.log")
            partial.replace(path)
        return path

    @cached_property
    def network(self) -> SignalNetwork:
        return SignalNetwork(self.net)

    @cached_property
    def peak_volumes(self) -> dict[str, float]:
        """Vehicles an hour by edge in the evening peak of the simulated weekday."""
        seeds = self.workflow.assumptions["runs.seeds"]
        first, last = self.settings.cases[0].window
        tables = [read_edges(self.workflow.get_folder(f"seed-{s}").edges) for s in seeds]
        rows = pd.concat(tables)
        rows = rows[rows["minute"].between(first, last, inclusive="left")]
        hours = (last - first) / 60
        return (rows.groupby("edge")["vehicles"].sum() / len(seeds) / hours).to_dict()

    @cached_property
    def junctions(self) -> dict[str, SignalJunction]:
        names, segments = name_roads(self.workflow.matcher)
        signals = self.network.list_signals()
        barriers = [node for signal in signals for node in self.network.list_nodes(signal)]
        return {
            chosen.key: self.network.read_junction(
                chosen, self.settings, barriers, names, self.peak_volumes, segments
            )
            for chosen in self.settings.junctions
        }

    # Runs

    def get_folder(self, key: RunKey) -> CaseFolder:
        return CaseFolder(self.folder / "runs" / str(key))

    def prepare_trips(self, case: str, seed: int, stop: threading.Event) -> None:
        """The trips and usual routes of a seed, which are the same for every plan."""
        folder = CaseFolder(self.folder / "trips" / case / f"seed-{seed}")
        scenario = self.scenarios[case]
        trips = self.runner.make_trips(scenario, seed)
        trips = self.runner.add_usual_routes(folder, trips, scenario, seed, stop)
        self.trips[case, seed] = trips

    def run(self, key: RunKey, plans: Mapping[str, SignalPlan], stop: threading.Event) -> None:
        """Simulate with these plans, unless the same run is already complete."""
        folder, scenario = self.get_folder(key), self.scenarios[key.case]
        assumptions = self.runner.get_assumptions(key.case)
        write_trips(self.trips[key.case, key.seed], assumptions, folder.trips)
        write_crossings(folder.people, self.workflow.signals, assumptions, key.seed)
        folder.closure.write_text("<additional/>\n", encoding="utf-8")
        times = Times.of(scenario, self.runner.settings)
        added = any(self.junctions[name].kind == HYPOTHETICAL for name in plans)
        net = self.net if added else self.workflow.paths.net
        job = SignalJob(
            options=tuple(self.runner.prepare_options(folder, scenario, key.seed, net)),
            begin=times.begin,
            window=(times.window_start, times.window_end),
            end=times.end,
            junctions=tuple(self.junctions.values()),
            plans=dict(plans),
            rules=self.rules,
            reach_m=self.settings["reach_m"],
            detector_m=self.settings["detector_m"],
        )
        described = repr(sorted((name, plan.to_dict()) for name, plan in plans.items()))
        content = [folder.trips.read_bytes(), folder.people.read_bytes(), described.encode()]
        checksum = hashlib.sha256(b"\0".join(content)).hexdigest()
        if folder.result.exists() and read_json(folder.result)["inputs_sha256"] == checksum:
            return
        folder.result.unlink(missing_ok=True)
        (folder.path / JOB).write_bytes(pickle.dumps(job))
        command = [sys.executable, "-m", "simulation.signal_run", folder.path]
        limit = 60 * self.settings.runs["run_limit_minutes"]
        seconds = run_command("A signal run", command, folder.log, limit, stop, PROJECT_ROOT)
        write_json(
            folder.result,
            {"seed": key.seed, "wall_seconds": round(seconds, 1), "inputs_sha256": checksum},
        )

    @property
    def clock(self) -> Path:
        return self.folder / "clock.json"

    def get_minutes(self) -> dict[str, float]:
        return read_json(self.clock) if self.clock.exists() else {}

    def run_all(self, stage: str, runs: Sequence[tuple[RunKey, Mapping[str, SignalPlan]]]) -> None:
        """Run several simulations at a time, within the time limit of the whole study."""
        before = self.get_minutes()
        limit, started = self.settings.runs["limit_minutes"], time.monotonic()
        stop = threading.Event()

        def measure() -> float:
            return (time.monotonic() - started) / 60

        needed = sorted({(k.case, k.seed) for k, _ in runs} - set(self.trips))
        try:
            with ThreadPoolExecutor(count_workers()) as pool:
                try:
                    list(pool.map(lambda pair: self.prepare_trips(*pair, stop), needed))
                    _ = self.net, self.junctions, self.workflow.signals
                    waiting = {pool.submit(self.run, key, plans, stop) for key, plans in runs}
                    done = 0
                    while waiting:
                        finished, waiting = wait(waiting, 1, FIRST_COMPLETED)
                        for future in finished:
                            future.result()
                            done += 1
                            logger.info("%s: %d of %d runs", stage, done, len(runs))
                        if sum(before.values()) + measure() > limit:
                            raise SimulationError(
                                f"The simulations would take longer than {limit} minutes"
                            )
                except BaseException:
                    stop.set()
                    for future in locals().get("waiting", ()):
                        future.cancel()
                    raise
        finally:
            minutes = before | {stage: round(before.get(stage, 0) + measure(), 2)}
            write_json(self.clock, minutes)

    def read_measured(self, key: RunKey) -> dict[str, Any]:
        return read_json(self.get_folder(key).path / MEASURED)

    # Plans

    def get_reference(self) -> Plans:
        """The mapped signals with the default plan, and no hypothetical signals."""
        return {
            key: build_plans(junction, {}, self.settings, 1, 1)[DEFAULT]
            for key, junction in self.junctions.items()
            if junction.kind != HYPOTHETICAL
        }

    def test(self) -> dict[str, float]:
        """Measure the speed of one run on its own."""
        key = RunKey("tuning", self.settings.cases[0].key, REFERENCE, self.get_seeds("tuning")[0])
        self.run_all("test", [(key, self.get_reference())])
        return {"seconds": read_json(self.get_folder(key).result)["wall_seconds"]}

    def get_seeds(self, stage: str) -> list[int]:
        return list(self.settings.runs[f"{stage}_seeds"])

    def measure_volumes(self, case: str) -> dict[str, dict[str, ApproachVolume]]:
        """Average traffic of an hour at each junction, from the tuning seeds only."""
        seeds, first = self.get_seeds("tuning"), self.scenarios[case]
        hours = (first.window_end - first.window_start) / 60 * len(seeds)
        tables = [
            self.read_measured(RunKey("tuning", case, REFERENCE, seed)) for seed in seeds
        ]
        return {
            key: {
                edge: add_volumes(
                    [table[key]["approaches"][edge]["turns"] for table in tables],
                    self.settings["passenger_car_units"],
                    hours,
                )
                for edge in junction.approaches
            }
            for key, junction in self.junctions.items()
        }

    def tune(self) -> dict[str, Any]:
        """Calculate all plans from the tuning seeds and choose their two free values."""
        seeds, cases = self.get_seeds("tuning"), [case.key for case in self.settings.cases]
        reference = self.get_reference()
        self.run_all(
            "tuning",
            [
                (RunKey("tuning", case, REFERENCE, seed), reference)
                for case in cases
                for seed in seeds
            ],
        )
        volumes = {case: self.measure_volumes(case) for case in cases}
        main = cases[0]
        trials = []
        for name, kind in (("gap_s", ACTUATED), ("decision_s", MAX_PRESSURE)):
            for value in self.settings.tuning[name]:
                plans = {
                    key: build_plans(junction, volumes[main][key], self.settings, value, value)[
                        kind
                    ]
                    for key, junction in self.junctions.items()
                }
                trials.append((name, value, f"{kind}-{value}", plans))
        self.run_all(
            "tuning",
            [
                (RunKey("tuning", main, variant, seed), plans)
                for _, _, variant, plans in trials
                for seed in seeds
            ],
        )
        chosen, tested = {}, []
        for name in ("gap_s", "decision_s"):
            rows = [
                (value, [self.measure_travel(RunKey("tuning", main, variant, s)) for s in seeds])
                for other, value, variant, _ in trials
                if other == name
            ]
            chosen[name] = choose_value(rows)
            tested += [
                {"name": name, "value": value, "travel_s": [round(v, 1) for v in travel]}
                for value, travel in rows
            ]
        plans = {
            case: {
                key: {
                    kind: plan.to_dict()
                    for kind, plan in build_plans(
                        junction,
                        volumes[case][key],
                        self.settings,
                        chosen["gap_s"],
                        chosen["decision_s"],
                    ).items()
                }
                for key, junction in self.junctions.items()
            }
            for case in cases
        }
        content = {
            "chosen": chosen,
            "tested": tested,
            "volumes": {
                case: {
                    key: {edge: dataclasses.asdict(v) for edge, v in rows.items()}
                    for key, rows in by_junction.items()
                }
                for case, by_junction in volumes.items()
            },
            "plans": plans,
        }
        write_json(self.folder / "plans.json", content)
        return content

    def measure_travel(self, key: RunKey) -> float:
        """Average time of all trips that could start, also of those without an end."""
        trips = self.read_result(key).trips
        return float(trips["travel_s"].mean())

    def read_result(self, key: RunKey) -> CaseResult:
        if (key.case, key.seed) not in self.trips:
            self.prepare_trips(key.case, key.seed, threading.Event())
        times = Times.of(self.scenarios[key.case], self.runner.settings)
        trips = self.trips[key.case, key.seed]
        return read_case(self.runner, self.get_folder(key), trips, {}, times)

    def describe_settings(self) -> dict[str, Any]:
        """Rules, cases and seeds as the page shows them."""
        settings = self.settings
        return {
            "rules": [{"key": name, **row} for name, row in settings.rules.items()],
            "design": [{"key": name, **row} for name, row in settings.design.items()],
            "cases": [
                {
                    "key": case.key,
                    "label": case.label,
                    "description": case.description,
                    "start_minute": case.window[0],
                    "end_minute": case.window[1],
                }
                for case in settings.cases
            ],
            "tuning_seeds": self.get_seeds("tuning"),
            "comparison_seeds": self.get_seeds("comparison"),
            "need_detectors": list(NEED_DETECTORS),
            "choice": dict(settings.choice),
        }

    # Comparison

    def list_variants(self, case: str, tuned: Mapping[str, Any]) -> dict[str, Plans]:
        reference = self.get_reference()
        variants = {REFERENCE: reference}
        for scope in SCOPES:
            for kind in COMPARED:
                changed = {
                    key: SignalPlan(**tuned["plans"][case][key][kind])
                    for key, junction in self.junctions.items()
                    if junction.kind == scope
                }
                if changed:
                    variants[f"{scope}-{kind}"] = reference | changed
        return variants

    def compare(self) -> dict[str, Any]:
        """Run every plan on the comparison seeds and compare it with the reference."""
        tuned = read_json(self.folder / "plans.json")
        seeds = self.get_seeds("comparison")
        if set(seeds) & set(self.get_seeds("tuning")):
            raise SimulationError("The seeds of the comparison were used to tune the plans")
        runs = [
            (RunKey("comparison", case.key, variant, seed), plans)
            for case in self.settings.cases
            for variant, plans in self.list_variants(case.key, tuned).items()
            for seed in seeds
        ]
        self.run_all("comparison", runs)
        return self.summarise()

    def summarise(self) -> dict[str, Any]:
        tuned = read_json(self.folder / "plans.json")
        seeds = self.get_seeds("comparison")
        comparisons, walls = [], []
        greens: dict[str, dict[str, Any]] = {}
        for case in self.settings.cases:
            variants = list(self.list_variants(case.key, tuned))
            keys = {v: [RunKey("comparison", case.key, v, s) for s in seeds] for v in variants}
            with ThreadPoolExecutor(count_workers()) as pool:
                cases = {
                    v: list(pool.map(self.read_result, keys[v])) for v in variants
                }
            measured = {v: [self.read_measured(key) for key in keys[v]] for v in variants}
            walls += [read_json(self.get_folder(k).result)["wall_seconds"]
                      for rows in keys.values() for k in rows]
            for variant in variants[1:]:
                scope, kind = variant.split("-", 1)
                pairs = list(zip(cases[REFERENCE], cases[variant], strict=True))
                area = self.describe_area(pairs)
                comparisons.append(
                    {
                        "case": case.key,
                        "scope": scope,
                        "plan": kind,
                        "verdict": judge(area["figures"]["travel_with_unfinished_s"]),
                        "area": area,
                        "approaches": self.compare_approaches(
                            scope, measured[REFERENCE], measured[variant]
                        ),
                        "seeds": [
                            {
                                "seed": seed,
                                "travel_before_s": round(float(a.trips["travel_s"].mean()), 1),
                                "travel_after_s": round(float(b.trips["travel_s"].mean()), 1),
                            }
                            for seed, (a, b) in zip(seeds, pairs, strict=True)
                        ],
                        "against": {
                            other: describe_difference(
                                [float(c.trips["travel_s"].mean()) for c in
                                 cases[f"{scope}-{other}"]],
                                [float(c.trips["travel_s"].mean()) for c in cases[variant]],
                                1,
                            )
                            for other in COMPARED
                            if other != kind
                        },
                    }
                )
            greens[case.key] = {
                key: {
                    kind: summarise_greens(
                        [row[key]["greens"] for row in measured[variant]], len(junction.phases)
                    )
                    for kind, variant in self.list_shown(junction)
                }
                for key, junction in self.junctions.items()
            }
        content = {
            "version": self.version,
            "simulation_version": self.workflow.version,
            "sumo_version": get_version(),
            "network_sha256": read_json(self.workflow.paths.network_results)["extract"]["sha256"],
            "generated_at": datetime.now(UTC).isoformat(),
            "inventory": list_inventory(
                self.workflow.matcher,
                SignalNetwork(self.workflow.paths.net),
                read_json(self.workflow.paths.roadside)["crossings"],
            ),
            "junctions": [self.describe_junction(j.key) for j in self.settings.junctions],
            "tuning": {name: tuned[name] for name in ("chosen", "tested", "volumes")},
            "plans": tuned["plans"],
            "greens": greens,
            "comparisons": comparisons,
            "minutes": self.get_minutes(),
            "runs": {"count": len(walls), "average_seconds": round(sum(walls) / len(walls), 1)},
        }
        write_json(self.results, content)
        return content

    def list_shown(self, junction: SignalJunction) -> Iterable[tuple[str, str]]:
        if junction.kind != HYPOTHETICAL:
            yield DEFAULT, REFERENCE
        for kind in COMPARED:
            yield kind, f"{junction.kind}-{kind}"

    def describe_area(self, pairs: Sequence[tuple[CaseResult, CaseResult]]) -> dict[str, Any]:
        segments = compare_segments(pairs)
        listed = list_roads(segments, set())
        return {
            "figures": compare_figures(pairs),
            "gained": pick_roads(listed["gained"], self.runner),
            "lost": pick_roads(listed["lost"], self.runner),
            "longer_queues": compare_junctions(pairs, self.runner),
        }

    def compare_approaches(
        self, scope: str, before: Sequence[Any], after: Sequence[Any]
    ) -> list[dict[str, Any]]:
        rows = []
        for key, junction in self.junctions.items():
            if junction.kind != scope:
                continue
            for approach in junction.outer:
                tables = [
                    [run[key]["approaches"][approach.edge] for run in side]
                    for side in (before, after)
                ]
                rows.append(
                    {
                        "junction": key,
                        "approach": approach.edge,
                        **{
                            name: describe_difference(
                                *([row[name] for row in side] for side in tables), digits
                            )
                            for name, digits in APPROACH_VALUES.items()
                        },
                    }
                )
        return rows

    def describe_junction(self, key: str) -> dict[str, Any]:
        chosen = next(j for j in self.settings.junctions if j.key == key)
        junction, network = self.junctions[key], self.network
        matcher = self.workflow.matcher
        points = [
            [float(network.junctions[n].attrib[axis]) for axis in ("x", "y")]
            for n in junction.nodes
        ]
        x, y = (sum(values) / len(points) for values in zip(*points, strict=True))
        longitude, latitude = matcher.projection.to_degrees(x, y)
        return {
            "key": key,
            "name": chosen.name,
            "kind": chosen.kind,
            "reason": chosen.reason,
            "longitude": round(longitude, 6),
            "latitude": round(latitude, 6),
            "approaches": [
                {
                    "approach": approach.edge,
                    "name": approach.name,
                    "side": find_side(network, approach.edge, x, y),
                    "lanes": approach.lane_count,
                    "crossing_m": approach.crossing_m,
                    "phases": junction.list_phases(approach.edge),
                    "segment_id": approach.segment_id,
                    "peak_vehicles": round(self.peak_volumes.get(approach.edge, 0)),
                }
                for approach in junction.outer
            ],
            "phases": len(junction.phases),
        }


SIDES = (
    "north",
    "north-east",
    "east",
    "south-east",
    "south",
    "south-west",
    "west",
    "north-west",
)


def find_side(network: SignalNetwork, edge: str, x: float, y: float) -> str:
    """The side from which a road reaches the junction."""
    # Very short edges say little, so the road before them counts.
    if network.get_length(edge) < SHORT_EDGE_M:
        before = [
            row["from"]
            for row in network.incoming[edge]
            if row["dir"] == "s" and not row["from"].startswith(":")
        ]
        edge = before[0] if before else edge
    lane = network.edges[edge].find("lane")
    assert lane is not None
    east, north = map(float, lane.attrib["shape"].split()[0].split(",")[:2])
    return SIDES[round(math.degrees(math.atan2(east - x, north - y)) / 45) % 8]


def judge(found: Mapping[str, Any]) -> str:
    """Whether a time became clearly shorter or longer."""
    if not found["clear"]:
        return "not_clear"
    return "better" if found["change"]["mean"] < 0 else "worse"


def add_volumes(
    tables: Sequence[Sequence[Sequence[Any]]], units: Mapping[str, float], hours: float
) -> ApproachVolume:
    exits: dict[str, float] = defaultdict(float)
    vehicles = weighted = 0.0
    for table in tables:
        for exit_edge, vehicle, count in table:
            exits[exit_edge] += count / hours
            vehicles += count / hours
            weighted += units[vehicle] * count / hours
    return ApproachVolume(vehicles, weighted, dict(exits))


def choose_value(rows: Sequence[tuple[float, Sequence[float]]]) -> float:
    """The first value, unless another one is clearly faster than it."""
    best, best_change = rows[0][0], 0.0
    for value, travel in rows[1:]:
        found = describe_difference(rows[0][1], travel)
        change = found["change"]["mean"]
        if found["clear"] and change < best_change:
            best, best_change = value, change
    return best


def summarise_greens(
    runs: Sequence[Sequence[Sequence[int]]], phases: int
) -> dict[str, Any]:
    """Length of the greens in the time window, and the first minutes of the first seed."""
    rows = []
    for phase in range(phases):
        seconds = [length for run in runs for p, _, length in run if p == phase]
        rows.append(
            {
                "mean": round(sum(seconds) / len(seconds), 1) if seconds else None,
                "shortest": min(seconds, default=None),
                "longest": max(seconds, default=None),
                "count": round(len(seconds) / len(runs), 1),
            }
        )
    example = [list(green) for green in runs[0] if green[1] < 300]
    return {"phases": rows, "example": example}
