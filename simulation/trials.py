"""Compares settings on short runs of the evening peak."""

import logging
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from simulation.aggregation import combine_edges
from simulation.assumptions import INTERVAL_MINUTES, Assumptions
from simulation.config import SimulationPaths
from simulation.demand import list_test_cars
from simulation.errors import SimulationError
from simulation.outputs import read_edges, read_stops, read_test_cars, subtract_stops
from simulation.runner import run_parallel, simulate
from simulation.stages import RING_NAME, Workflow, describe_spread
from simulation.state import read_json, write_json

logger = logging.getLogger(__name__)

DEMAND_GROUP = "demand"
TRIALS_FILE = Path(__file__).with_name("trials.toml")
# The roads fill up before the measured hour, which lies in the published evening peak.
WARM_UP_START, TRIAL_START, TRIAL_END = 16 * 3600 + 2400, 17 * 3600, 18 * 3600


@dataclass(frozen=True)
class Trial:
    name: str
    group: str
    description: str
    change: dict[str, Any]
    seeds: tuple[int, ...]


def read_trials(path: Path = TRIALS_FILE) -> list[Trial]:
    content = tomllib.loads(path.read_text(encoding="utf-8"))
    trials = []
    for row in content.get("trial", []):
        # Settings were compared from the same starting point, which is kept when the
        # chosen values change. Trials of the demand start from the chosen values.
        start = {} if row["group"] == DEMAND_GROUP else content.get("start", {})
        change = start | row["change"]
        trials.append(Trial(**{**row, "change": change, "seeds": tuple(row["seeds"])}))
    if len({trial.name for trial in trials}) != len(trials):
        raise SimulationError("A trial is listed twice")
    return trials


def apply_changes(assumptions: Assumptions, change: dict[str, Any]) -> Assumptions:
    """Replace values. A table replaces only the entries that it names."""
    entries = dict(assumptions.entries)
    for key, value in change.items():
        if key not in entries:
            raise SimulationError(f"The trial changes the unknown assumption {key}")
        known = entries[key].value
        if isinstance(known, dict) and isinstance(value, dict):
            value = known | value
        entries[key] = replace(entries[key], value=value)
    return Assumptions(entries)


def create_workflow(workflow: Workflow, trial: Trial) -> Workflow:
    """A workflow with a folder of its own, as some settings change the network."""
    paths = SimulationPaths(workflow.paths.trials / trial.name)
    assumptions = apply_changes(workflow.assumptions, trial.change)
    other = Workflow(paths, workflow.network_paths, assumptions)
    # Reading the roads takes most of the time and is the same for all.
    other.study, other.places = workflow.study, workflow.places
    return other


def plan_run(workflow: Workflow, seed: int) -> Callable[[], dict]:
    trips = workflow.make_trips(seed)
    chosen = trips[trips["depart"].between(WARM_UP_START, TRIAL_END)].reset_index(drop=True)
    return partial(
        simulate,
        workflow.paths.net,
        workflow.get_folder(f"seed-{seed}"),
        chosen,
        workflow.assumptions,
        seed,
        WARM_UP_START,
        TRIAL_END,
        TRIAL_START,
        signals=workflow.signals,
        test_cars=list_test_cars(workflow.ring, workflow.assumptions),
    )


def measure(workflow: Workflow, seed: int) -> dict[str, float]:
    """Speeds between 17:00 and 18:00 and the problems of the whole short run."""
    folder = workflow.get_folder(f"seed-{seed}")
    statistics = read_json(folder.result)["statistics"]
    stops = read_stops(folder.stops, INTERVAL_MINUTES)
    edges = subtract_stops(read_edges(folder.edges), stops)
    rows = combine_edges(edges, workflow.get_matches())
    ring = {s.id for s in workflow.study.segments if s.name == RING_NAME}
    on_ring = rows[rows["segment_id"].isin(ring)]
    laps = read_test_cars(folder.test_cars)
    laps = laps[laps["minute"] >= TRIAL_START / 60]
    hours = (TRIAL_END - TRIAL_START) / 3600
    return {
        "journey_kmh": len(laps) / (1 / laps["journey_kmh"]).sum() if len(laps) else np.nan,
        "laps": len(laps),
        "ring_kmh": 3.6 * on_ring["metres"].sum() / on_ring["seconds"].sum(),
        "ring_vehicles_per_hour": on_ring.groupby("segment_id")["vehicles"].sum().max() / hours,
        "area_kmh": 3.6 * rows["metres"].sum() / rows["seconds"].sum(),
        "standing": rows["waiting_s"].sum() / (TRIAL_END - TRIAL_START),
        "running_at_the_end": statistics["running"],
        "waiting_to_enter": statistics["waiting"],
        "overlaps": statistics["collisions"],
        "teleports": statistics["teleports"]["total"],
        "emergency_stops": statistics["emergency_stops"],
    }


def run_trials(workflow: Workflow, names: set[str] | None = None) -> list[dict]:
    """Run all trials, or those with these names, and save every result."""
    trials = [t for t in read_trials() if names is None or t.name in names]
    others, jobs = [], []
    for trial in trials:
        other = create_workflow(workflow, trial)
        other.network()
        others.append(other)
        jobs += [plan_run(other, seed) for seed in trial.seeds]
    run_parallel(jobs)
    path = workflow.paths.trials / "results.json"
    known = {row["name"]: row for row in read_json(path)} if path.exists() else {}
    results = []
    for trial, other in zip(trials, others, strict=True):
        values = [measure(other, seed) for seed in trial.seeds]
        spread: dict[str, Any] = {}
        for name in values[0]:
            numbers = [float(v[name]) for v in values if not np.isnan(v[name])]
            spread |= describe_spread(name, numbers)
        results.append(
            {
                "name": trial.name,
                "group": trial.group,
                "description": trial.description,
                "change": trial.change,
                "seeds": list(trial.seeds),
                **spread,
            }
        )
        known[trial.name] = results[-1]
        logger.info(
            "%-28s test cars %5.1f, ring %5.1f, area %5.1f km/h, standing %4.0f, "
            "overlaps %3.0f, teleports %3.0f, emergency stops %3.0f",
            trial.name,
            *(
                spread[name]
                for name in (
                    "journey_kmh",
                    "ring_kmh",
                    "area_kmh",
                    "standing",
                    "overlaps",
                    "teleports",
                    "emergency_stops",
                )
            ),
        )
    order = [trial.name for trial in read_trials()]
    write_json(path, [known[name] for name in order if name in known])
    return results
