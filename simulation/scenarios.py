"""Describes scenarios of the Digital Twin: closed roads, a time window and a demand level."""

import hashlib
import json
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import igraph
import numpy as np
import pandas as pd

from simulation.assumptions import INTERVAL_MINUTES, Assumptions, check
from simulation.demand import (
    HEAVY,
    draw_vehicles,
    find_usable_edges,
)
from simulation.errors import SimulationError
from simulation.matching import Matcher
from simulation.roadside import PathFinder

SCENARIOS_FILE = Path(__file__).with_name("scenarios.toml")
DIRECTIONS = ("both", "forward", "backward")
# A trip passes the ring only if this makes its way at most this much longer.
LONGEST_DETOUR = 1.5


@dataclass(frozen=True, order=True)
class Closure:
    """A closed road segment. `forward` is the direction in which the road is stored."""

    segment_id: int
    direction: str = "both"


@dataclass(frozen=True)
class Scenario:
    """Times are minutes after midnight, local time."""

    name: str
    closures: tuple[Closure, ...]
    closure_start: int
    closure_end: int
    window_start: int
    window_end: int
    level: str

    @classmethod
    def from_dict(cls, content: Mapping[str, Any]) -> "Scenario":
        closures = (Closure(**closure) for closure in content["closures"])
        return cls(**{**content, "closures": tuple(sorted(closures))})

    @property
    def closure_seconds(self) -> tuple[int, int]:
        return self.closure_start * 60, self.closure_end * 60

    @property
    def window_seconds(self) -> tuple[int, int]:
        return self.window_start * 60, self.window_end * 60


@dataclass(frozen=True)
class Level:
    key: str
    label: str
    description: str
    centre_trips: int
    change: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScenarioSettings:
    limits: Mapping[str, Any]
    runs: Mapping[str, Any]
    levels: Mapping[str, Level]
    examples: tuple[Mapping[str, Any], ...]

    @property
    def version(self) -> str:
        """Changes with everything that has an effect on a result."""
        levels = {
            key: [level.centre_trips, dict(level.change)] for key, level in self.levels.items()
        }
        runs = {name: self.runs[name] for name in ("seeds", "warm_up_minutes", "clearing_minutes")}
        content = json.dumps([runs, levels], sort_keys=True)
        return hashlib.sha256(content.encode()).hexdigest()[:12]

    def get_level(self, key: str) -> Level:
        try:
            return self.levels[key]
        except KeyError:
            raise SimulationError(f"There is no demand level {key}") from None


def read_settings(path: Path = SCENARIOS_FILE) -> ScenarioSettings:
    try:
        content = tomllib.loads(path.read_text(encoding="utf-8"))
        levels = [Level(**row) for row in content["level"]]
        return ScenarioSettings(
            limits=content["limits"],
            runs=content["runs"],
            levels={level.key: level for level in levels},
            examples=tuple(content["example"]),
        )
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise SimulationError(f"{path.name} cannot be read: {exc}") from exc


def parse_minutes(time: str) -> int:
    hours, minutes = time.split(":")
    return int(hours) * 60 + int(minutes)


def list_examples(settings: ScenarioSettings, matcher: Matcher) -> list[Scenario]:
    """Every example at every demand level."""
    scenarios = []
    for example in settings.examples:
        closures = [Closure(**closure) for closure in example.get("closures", ())]
        if street := example.get("closed_street"):
            closures += [Closure(s.id) for s in matcher.study.segments if s.name == street]
        times = {
            name: parse_minutes(example[name])
            for name in ("closure_start", "closure_end", "window_start", "window_end")
        }
        scenarios += [
            Scenario(example["name"], tuple(sorted(closures)), level=level, **times)
            for level in settings.levels
        ]
    return scenarios


def check_scenario(scenario: Scenario, settings: ScenarioSettings, known: Iterable[int]) -> None:
    """Refuse a scenario that cannot be run. The API checks the same rules first."""
    limits = settings.limits
    settings.get_level(scenario.level)
    problems = []
    numbers = [closure.segment_id for closure in scenario.closures]
    if not 1 <= len(numbers) <= limits["most_closed_roads"]:
        problems.append(f"between 1 and {limits['most_closed_roads']} roads can be closed")
    if len(set(numbers)) != len(numbers):
        problems.append("a road is closed twice")
    if set(numbers) - set(known):
        problems.append("a closed road is not part of the simulation")
    if any(closure.direction not in DIRECTIONS for closure in scenario.closures):
        problems.append("a closed direction is unknown")
    (start, end), (first, last) = scenario.closure_seconds, scenario.window_seconds
    if not first <= start < end <= last:
        problems.append("the closure does not lie within the time window")
    if any(second % (INTERVAL_MINUTES * 60) for second in (start, end, first, last)):
        problems.append(f"times are not in steps of {INTERVAL_MINUTES} minutes")
    for subject, name, minutes in (
        ("time window", "window", (last - first) / 60),
        ("closure", "closure", (end - start) / 60),
    ):
        if not limits[f"shortest_{name}_minutes"] <= minutes <= limits[f"longest_{name}_minutes"]:
            problems.append(f"the {subject} is too short or too long")
    if first / 60 < parse_minutes(limits["earliest_time"]) or last / 60 > parse_minutes(
        limits["latest_time"]
    ):
        problems.append("the time window is outside the simulated day")
    if problems:
        raise SimulationError(f"The scenario cannot be run: {'; '.join(problems)}")


# Demand


def apply_level(assumptions: Assumptions, level: Level) -> Assumptions:
    changed = assumptions.replace_values(level.change)
    check(changed)
    return changed


def add_centre_trips(
    trips: pd.DataFrame,
    matcher: Matcher,
    terminals: dict[str, Any],
    ring: list[str],
    assumptions: Assumptions,
    level: Level,
    seed: int,
) -> pd.DataFrame:
    """Add trips between two edges of the area that pass the ring on their way.

    The other trips stay the same, because these are drawn from a sequence of their own.
    """
    if not level.centre_trips:
        return trips.assign(via=None)
    rng = np.random.default_rng([seed, 3])
    departures, vehicles = draw_vehicles(rng, assumptions, level.centre_trips)
    origins, destinations, passing = (np.empty(len(departures), object) for _ in range(3))
    for heavy in (False, True):
        rows = np.flatnonzero(np.isin(vehicles, sorted(HEAVY)) == heavy)
        if not len(rows):
            continue
        name, vehicle_class = ("heavy", "bus") if heavy else ("light", "passenger")
        ways = list_centre_ways(matcher, terminals[name], ring, vehicle_class)
        weights = ways["weight"].to_numpy()
        drawn = ways.iloc[rng.choice(len(ways), size=len(rows), p=weights / weights.sum())]
        origins[rows] = drawn["origin"]
        destinations[rows] = drawn["destination"]
        passing[rows] = drawn["via"]
    added = pd.DataFrame(
        {
            "depart": np.round(departures, 1),
            "vehicle": vehicles,
            "kind": "through",
            "origin": origins,
            "destination": destinations,
            "first_stop": None,
            "last_stop": None,
            "calls": [[] for _ in vehicles],
            "via": passing,
        }
    )
    # Lists of dictionaries keep None, which pandas would replace in a joined table.
    rows = [*trips.assign(via=None).to_dict("records"), *added.to_dict("records")]
    combined = pd.DataFrame(rows).astype({"via": object, "first_stop": object})
    combined = combined.where(combined.notna(), None)
    return combined.sort_values("depart", kind="stable", ignore_index=True)


def list_centre_ways(
    matcher: Matcher, terminals: Any, ring: list[str], vehicle_class: str
) -> pd.DataFrame:
    """Pairs of entry and exit for which the ring lies roughly on the way, with weights."""
    finder = PathFinder(matcher, vehicle_class)
    ring = [edge for edge in ring if edge in finder.number]
    entries, exits = terminals.entries, terminals.exits

    def measure(starts: Iterable[str], ends: Iterable[str]) -> np.ndarray:
        return np.array(
            finder.graph.distances(
                [finder.number[name] for name in starts],
                [finder.number[name] for name in ends],
                weights=finder.weights,
            )
        )

    over_ring = measure(entries.edges, ring)[:, None, :] + measure(ring, exits.edges).T[None]
    best = over_ring.argmin(axis=2)
    length = over_ring.min(axis=2)
    direct = measure(entries.edges, exits.edges)
    apart = np.hypot(*(entries.positions[:, None] - exits.positions[None]).transpose(2, 0, 1))
    # Vehicles that would turn round at the ring are not on their way through.
    suitable = np.isfinite(length) & (length <= LONGEST_DETOUR * direct) & (apart > 1000)
    rows, columns = np.nonzero(suitable)
    if not len(rows):
        raise SimulationError(f"No way through the area passes the ring for {vehicle_class}")
    return pd.DataFrame(
        {
            "origin": entries.edges[rows],
            "destination": exits.edges[columns],
            "via": np.array(ring, dtype=object)[best[rows, columns]],
            "weight": entries.weights[rows] * exits.weights[columns],
        }
    )


# Effect of a closure on the network


@dataclass(frozen=True)
class ClosedRoads:
    """Edges that are closed, and those that cannot be used because of it.

    `lost_starts` cannot be left and `lost_ends` cannot be reached, by group of vehicles.
    """

    closed: frozenset[str]
    lost_starts: Mapping[str, frozenset[str]]
    lost_ends: Mapping[str, frozenset[str]]

    @property
    def isolated(self) -> frozenset[str]:
        """Open edges that light vehicles can no longer both reach and leave."""
        return (self.lost_starts["light"] | self.lost_ends["light"]) - self.closed


def close_roads(matcher: Matcher, closures: Iterable[Closure]) -> ClosedRoads:
    closed = set()
    for closure in closures:
        for match in matcher.by_segment.get(closure.segment_id, []):
            if closure.direction in ("both", "backward" if match.backward else "forward"):
                closed.add(match.edge)
    if not closed:
        raise SimulationError("None of the roads can be closed in this direction")
    starts, ends = {}, {}
    for group, vehicle_class in (("light", "passenger"), ("heavy", "bus")):
        before = find_usable_edges(matcher.network, vehicle_class)
        after = find_usable_edges(matcher.network, vehicle_class, closed)
        starts[group] = frozenset(before[0] - after[0])
        ends[group] = frozenset(before[1] - after[1])
    return ClosedRoads(frozenset(closed), starts, ends)


def describe_isolated(matcher: Matcher, roads: ClosedRoads) -> dict[str, Any]:
    """Segments that are cut off in at least one direction."""
    numbers = sorted({matcher.matches[edge].segment for edge in roads.isolated} - {None})
    segments = [matcher.segments[number] for number in numbers]
    return {
        "segments": numbers,
        "length_m": round(sum(segment.length_m for segment in segments)),
        "share": sum(s.length_m for s in segments) / matcher.study.length_m,
    }


def describe_graph(matcher: Matcher) -> dict[str, Any]:
    """The network for light vehicles by segment and direction, for checks without SUMO.

    `arcs` holds the segment and whether it runs against the stored direction, `links` the
    pairs of arcs that follow each other.
    """
    network = matcher.network
    names = [
        name
        for name, match in matcher.matches.items()
        if match.segment is not None and "passenger" in network.edges[name].vehicle_classes
    ]
    number = {name: index for index, name in enumerate(names)}
    links = [
        [number[start], number[end]]
        for start in names
        for end in network.list_following(start, "passenger")
        if end in number
    ]
    graph = igraph.Graph(n=len(names), edges=links, directed=True)
    main = set(max(graph.connected_components(mode="strong"), key=len))
    arcs = [
        [matcher.matches[name].segment, int(matcher.matches[name].backward), int(index in main)]
        for index, name in enumerate(names)
    ]
    return {"arcs": arcs, "links": links}
