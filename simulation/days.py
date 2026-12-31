"""Simulates further days: normal ones, and ones with incidents of known place and time.

They show what is normal and whether unusual traffic is found. The simulated weekday of the
City Traffic page does not change.
"""

import logging
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from functools import cached_property, partial
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

import numpy as np
import pandas as pd

from simulation.aggregation import calculate_free_flow, calculate_seed, combine_edges
from simulation.assumptions import INTERVAL_MINUTES
from simulation.closures import ScenarioRunner, run_scenario
from simulation.comparison import compare_runs
from simulation.demand import list_test_cars
from simulation.errors import SimulationError
from simulation.matching import Edge, Matcher
from simulation.outputs import read_edges, read_stops, subtract_stops
from simulation.runner import run_parallel, simulate_day
from simulation.scenarios import Closure, Scenario, close_roads, parse_minutes
from simulation.stages import Workflow
from simulation.state import read_json, write_json

logger = logging.getLogger(__name__)

INCIDENTS_FILE = Path(__file__).with_name("incidents.toml")
BLOCKED_LANE, BLOCKED_DIRECTION, SLOW_SECTION = "blocked_lane", "blocked_direction", "slow_section"
INCIDENT_ID = "incident"
MOST_DRAWS = 1_000


@dataclass(frozen=True)
class Incident:
    """A disturbance on one direction of a road. Times are minutes after midnight."""

    kind: str
    segment_id: int
    road: str | None
    edges: tuple[str, ...]
    start: int
    end: int
    usual_vehicles: float


@dataclass(frozen=True)
class DaySettings:
    normal: Mapping[str, Any]
    incidents: Mapping[str, Any]
    control: Mapping[str, Any]


def read_day_settings(path: Path = INCIDENTS_FILE) -> DaySettings:
    try:
        settings = DaySettings(**tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise SimulationError(f"{path.name} cannot be read: {exc}") from exc
    seeds = [*settings.normal["seeds"], *settings.incidents["seeds"]]
    if len(set(seeds)) != len(seeds):
        raise SimulationError("A day with incidents must not share its seed with a normal day")
    return settings


# Incidents


def list_directions(matcher: Matcher, shortest_m: float) -> dict[int, list[list[Edge]]]:
    """The edges of every direction of each road that is long enough for an incident."""
    found: dict[int, list[list[Edge]]] = {}
    for segment, matches in matcher.by_segment.items():
        if not matcher.is_complete(segment):
            continue
        for backward in (False, True):
            edges = [matcher.network.edges[m.edge] for m in matches if m.backward == backward]
            if edges and sum(edge.length_m for edge in edges) >= shortest_m:
                found.setdefault(segment, []).append(edges)
    return found


def can_have(kind: str, edges: Sequence[Edge], vehicle_m: float) -> bool:
    longest = max(edges, key=lambda edge: edge.length_m)
    if kind == SLOW_SECTION:
        return True
    # The vehicle needs space on the edge, and those behind it as well.
    return longest.length_m >= 3 * vehicle_m and (longest.lanes > 1) == (kind == BLOCKED_LANE)


def draw_incidents(
    matcher: Matcher, usual: pd.Series, settings: DaySettings
) -> dict[int, list[Incident]]:
    """Draw the incidents of every day, before any of these days is simulated.

    `usual` holds the average vehicles of normal days by segment and minute.
    """
    rules = settings.incidents
    rng = np.random.default_rng(rules["draw_seed"])
    names = {segment.id: segment.name for segment in matcher.study.segments}
    directions = list_directions(matcher, rules["shortest_road_m"])
    kinds, lengths, traffic = rules["kinds"], rules["lengths_minutes"], rules["traffic"]
    used: set[int] = set()
    days = {}
    for day, seed in enumerate(rules["seeds"]):
        order = rng.permutation(len(traffic))
        incidents = []
        for number, period in enumerate(rules["periods"]):
            first, last = map(parse_minutes, period)
            steps = range(first, last + 1, rules["start_step_minutes"])
            start = int(rng.choice(steps))
            # Every kind and length occurs in every period and on roads with much and little
            # traffic.
            kind = kinds[(day + number) % len(kinds)]
            length = int(rng.choice(lengths))
            lowest, highest = traffic[order[number]]
            minute = start // INTERVAL_MINUTES * INTERVAL_MINUTES
            level = usual.xs(minute, level="minute")
            candidates = [
                (segment, edges)
                for segment in level.index[(level >= lowest) & (level < highest)]
                if segment not in used
                for edges in directions.get(segment, ())
                if can_have(kind, edges, rules["blocking_vehicle_m"])
            ]
            if not candidates:
                raise SimulationError(f"No road is suitable for {kind} at {minute} minutes")
            segment, edges = candidates[int(rng.integers(len(candidates)))]
            used.add(segment)
            chosen = (
                edges
                if kind == SLOW_SECTION
                else [max(edges, key=lambda edge: edge.length_m)]
            )
            incidents.append(
                Incident(
                    kind=kind,
                    segment_id=int(segment),
                    road=names[segment],
                    edges=tuple(edge.id for edge in chosen),
                    start=start,
                    end=start + length,
                    usual_vehicles=round(float(level[segment]), 1),
                )
            )
        days[seed] = incidents
    return days


def describe_incidents(
    incidents: Sequence[Incident], matcher: Matcher, settings: DaySettings
) -> str:
    """The incidents for SUMO: a vehicle that stands in a lane, or a lower speed."""
    length = settings.incidents["blocking_vehicle_m"]
    slow = settings.incidents["slow_section_kmh"] / 3.6
    # It must reach its place at once and is no larger than a truck.
    lines = [
        f'<vType id="{INCIDENT_ID}" vClass="truck" length="{length}" width="2.3" '
        'accel="2" decel="4"/>'
    ]
    for number, incident in sorted(enumerate(incidents), key=lambda item: item[1].start):
        begin, end = incident.start * 60, incident.end * 60
        name = f"{INCIDENT_ID}-{number}"
        if incident.kind == SLOW_SECTION:
            lanes = " ".join(
                f"{edge}_{lane}"
                for edge in incident.edges
                for lane in range(matcher.network.edges[edge].lanes)
            )
            lines.append(
                f'<variableSpeedSign id="{name}" lanes={quoteattr(lanes)}>'
                f'<step time="{begin}" speed="{slow:.2f}"/>'
                f'<step time="{end}" speed="-1"/></variableSpeedSign>'
            )
            continue
        edge = matcher.network.edges[incident.edges[0]]
        # It stands in the second half, so that vehicles behind it have some space.
        position = max(edge.length_m * 0.6, 2 * length)
        lines.append(
            f'<vehicle id="{name}" type="{INCIDENT_ID}" depart="{begin}" departLane="0" '
            f'departPos="{position:.1f}" departSpeed="0"><route edges={quoteattr(edge.id)}/>'
            f'<stop lane={quoteattr(edge.id + "_0")} endPos="{position + 1:.1f}" until="{end}"/>'
            "</vehicle>"
        )
    return "<additional>\n" + "\n".join(lines) + "\n</additional>\n"


# Days


@dataclass
class DayRunner:
    workflow: Workflow
    settings: DaySettings

    @cached_property
    def free_flow(self) -> pd.Series:
        reference = read_edges(self.workflow.get_folder("reference").edges)
        return calculate_free_flow(reference, self.workflow.get_matches())

    def read_weekday(self) -> pd.DataFrame:
        """The stored days of the City Traffic page."""
        if read_json(self.workflow.paths.summary)["version"] != self.workflow.version:
            raise SimulationError(
                "The simulated weekday belongs to other roads or assumptions. Repeat it first"
            )
        return pd.read_parquet(self.workflow.paths.seed_intervals)

    @cached_property
    def incidents(self) -> dict[int, list[Incident]]:
        usual = self.read_weekday().groupby(["segment_id", "minute"])["vehicles"].mean()
        return draw_incidents(self.workflow.matcher, usual, self.settings)

    def plan(self, seed: int, incidents: Sequence[Incident]) -> partial:
        workflow = self.workflow
        return partial(
            simulate_day,
            workflow.paths.net,
            workflow.get_folder(f"{'incidents' if incidents else 'seed'}-{seed}"),
            workflow.make_trips(seed),
            workflow.assumptions,
            seed,
            workflow.signals,
            list_test_cars(workflow.ring, workflow.assumptions),
            describe_incidents(incidents, workflow.matcher, self.settings) if incidents else None,
        )

    def summarise(self, seed: int, folder: str) -> pd.DataFrame:
        """Speeds, counts and queues of one day by road and interval."""
        run = self.workflow.get_folder(folder)
        edges = subtract_stops(read_edges(run.edges), read_stops(run.stops, INTERVAL_MINUTES))
        rows = calculate_seed(combine_edges(edges, self.workflow.get_matches()), self.free_flow)
        return rows.reset_index().assign(seed=seed)

    def run(self) -> dict[str, Any]:
        """Simulate all days that are not finished yet and combine their results."""
        paths, normal = self.workflow.paths, self.settings.normal["seeds"]
        weekday = self.read_weekday()
        if used := set(weekday["seed"]) & {*normal, *self.settings.incidents["seeds"]}:
            raise SimulationError(f"The weekday already uses the seeds {sorted(used)}")
        # Each group has one run for each seed, so all of its runs end at about the same time.
        results = run_parallel([self.plan(seed, ()) for seed in normal])
        results += run_parallel([self.plan(*day) for day in self.incidents.items()])
        paths.days.mkdir(parents=True, exist_ok=True)
        days = [self.summarise(seed, f"seed-{seed}") for seed in normal]
        pd.concat([weekday, *days], ignore_index=True).to_parquet(paths.normal_days, index=False)
        days = [self.summarise(seed, f"incidents-{seed}") for seed in self.incidents]
        pd.concat(days, ignore_index=True).to_parquet(paths.incident_days, index=False)
        summary = {
            "version": self.workflow.version,
            "normal_seeds": sorted({*map(int, weekday["seed"]), *normal}),
            "added_seeds": list(normal),
            "incident_days": {
                str(seed): [asdict(incident) for incident in incidents]
                for seed, incidents in self.incidents.items()
            },
            "runs": [
                {
                    "seed": result["seed"],
                    "wall_seconds": result["wall_seconds"],
                    "teleported": result["statistics"]["teleports"]["total"],
                    "inserted": result["statistics"]["inserted"],
                }
                for result in results
            ],
        }
        write_json(paths.days_summary, summary)
        return read_json(paths.days_summary)


# Control


def choose_unused_road(matcher: Matcher, usual: pd.Series) -> int:
    """The road with the least traffic that somebody uses and that cuts off no other road."""
    for segment in usual[usual > 0].sort_values(kind="stable").index:
        if not matcher.is_complete(segment):
            continue
        try:
            roads = close_roads(matcher, (Closure(int(segment)),))
        except SimulationError:
            continue  # Without it, no roads are connected.
        if not roads.isolated:
            return int(segment)
    raise SimulationError("Every road with traffic is needed to reach another one")


def run_control(runner: ScenarioRunner, settings: DaySettings) -> dict[str, Any]:
    """Close an almost unused road, which should change nothing."""
    runs = {**runner.settings.runs, "seeds": settings.control["seeds"]}
    runner = ScenarioRunner(runner.workflow, replace(runner.settings, runs=runs))
    start, end = map(parse_minutes, settings.control["window"])
    rows = pd.read_parquet(runner.paths.seed_intervals)
    rows = rows[
        rows["minute"].between(start, end - 1) & rows["seed"].isin(runner.settings.runs["seeds"])
    ]
    segment = choose_unused_road(
        runner.workflow.matcher, rows.groupby("segment_id")["vehicles"].sum()
    )
    scenario = Scenario(
        "Control", (Closure(segment),), start, end, start, end, settings.control["level"]
    )
    trips, impossible, roads = run_scenario(runner, scenario, "control")
    results, segments = compare_runs(runner, scenario, "control", trips, impossible, roads)
    clear = segments[segments["vehicles_clear"] | segments["standing_clear"]]
    busy = clear[clear[["vehicles_before", "vehicles_after"]].max(axis=1) >= 10]
    content = {
        "version": runner.version,
        "segment_id": segment,
        "vehicles_before": float(
            segments.set_index("segment_id")["vehicles_before"].get(segment, 0.0)
        ),
        "roads": len(segments),
        "roads_clear": len(clear),
        "roads_clear_with_traffic": len(busy),
        **{name: results[name] for name in ("figures", "seeds")},
    }
    write_json(runner.paths.days / "control.json", content)
    return content
