"""Describes signals: where they are, which directions conflict, and the rules of every plan."""

import hashlib
import json
import math
import tomllib
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from simulation.errors import SimulationError
from simulation.matching import Matcher
from simulation.scenarios import parse_minutes

SIGNALS_FILE = Path(__file__).with_name("signals.toml")
MAPPED, GUESSED, HYPOTHETICAL = "mapped", "guessed", "hypothetical"
KINDS = (MAPPED, GUESSED, HYPOTHETICAL)
LANE_WIDTH_M = 3.5
# People crossing hold up traffic with a device that SUMO treats as a signal. Its number is
# negative, and it is no signal on the road.
CROSSING_PREFIX = "-"


@dataclass(frozen=True)
class SignalCase:
    key: str
    label: str
    description: str
    window: tuple[int, int]  # Minutes after midnight
    centre_trips: int


@dataclass(frozen=True)
class ChosenJunction:
    key: str
    name: str
    signal: str
    kind: str
    reason: str


@dataclass(frozen=True)
class SignalSettings:
    rules: Mapping[str, Mapping[str, Any]]
    design: Mapping[str, Mapping[str, Any]]
    tuning: Mapping[str, Sequence[float]]
    runs: Mapping[str, Any]
    choice: Mapping[str, Any]
    junctions: tuple[ChosenJunction, ...]
    cases: tuple[SignalCase, ...]

    def __getitem__(self, name: str) -> Any:
        return (self.rules.get(name) or self.design[name])["value"]

    @cached_property
    def version(self) -> str:
        """Changes with everything that has an effect on a result."""

        def get_values(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
            return {name: row["value"] for name, row in rows.items()}

        runs = {name: value for name, value in self.runs.items() if "limit" not in name}
        content = [
            get_values(self.rules),
            get_values(self.design),
            dict(self.tuning),
            runs,
            [(j.signal, j.kind) for j in self.junctions],
            [(case.key, case.window, case.centre_trips) for case in self.cases],
        ]
        text = json.dumps(content, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]


def read_signal_settings(path: Path = SIGNALS_FILE) -> SignalSettings:
    try:
        content = tomllib.loads(path.read_text(encoding="utf-8"))
        settings = SignalSettings(
            rules=content["rules"],
            design=content["design"],
            tuning=content["tuning"],
            runs=content["runs"],
            choice=content["choice"],
            junctions=tuple(ChosenJunction(**row) for row in content["junction"]),
            cases=tuple(
                SignalCase(**{**row, "window": tuple(parse_minutes(t) for t in row["window"])})
                for row in content["case"]
            ),
        )
    except (OSError, KeyError, TypeError, ValueError, tomllib.TOMLDecodeError) as exc:
        raise SimulationError(f"{path.name} cannot be read: {exc}") from exc
    check_settings(settings)
    return settings


def check_settings(settings: SignalSettings) -> None:
    problems = []
    for name, row in (settings.rules | settings.design).items():
        if not str(row.get("source", "")).strip():
            problems.append(f"{name} has no source")
    tuning, comparison = (set(settings.runs[f"{n}_seeds"]) for n in ("tuning", "comparison"))
    if tuning & comparison:
        problems.append("the same seed is used to tune and to compare the plans")
    if len(comparison) < 5:
        problems.append("the comparison needs at least 5 seeds")
    if settings["shortest_green_s"] > settings["longest_green_s"]:
        problems.append("the shortest green is longer than the longest")
    if any(junction.kind not in KINDS for junction in settings.junctions):
        problems.append("a junction has an unknown kind of signal")
    if problems:
        raise SimulationError(f"The signal settings are not valid: {'; '.join(problems)}")


# Rules


@dataclass(frozen=True)
class Rules:
    """Times in seconds that every plan keeps."""

    amber: int
    all_red: int
    longest_green: int
    longest_red: int

    @classmethod
    def of(cls, settings: SignalSettings) -> "Rules":
        names = ("amber_s", "all_red_s", "longest_green_s", "longest_red_s")
        return cls(*(settings[name] for name in names))

    @property
    def change(self) -> int:
        return self.amber + self.all_red


def get_crossing_seconds(width_m: float, settings: SignalSettings) -> int:
    """Time that a pedestrian needs to react and to cross a road."""
    return math.ceil(settings["walking_start_s"] + width_m / settings["walking_speed_ms"])


# Junctions


@dataclass(frozen=True)
class Link:
    """A way from one lane over a junction. The index is its place in the signal state."""

    index: int
    approach: str
    lane: int
    exit: str
    foes: frozenset[int]
    yields: frozenset[int] = frozenset()  # Ways to which it gives way


@dataclass(frozen=True)
class Approach:
    """A road that leads to the signal.

    `lanes` holds the distance from the end of every lane to the stop line.
    """

    edge: str
    name: str
    lane_count: int
    crossing_m: float  # Width of the road that pedestrians cross here, both directions
    inner: bool  # Between the parts of one junction
    lanes: Mapping[str, float]
    segment_id: int | None = None


@dataclass(frozen=True)
class SignalJunction:
    key: str
    signal: str
    kind: str
    nodes: tuple[str, ...]
    links: tuple[Link, ...]
    approaches: Mapping[str, Approach]
    exits: Mapping[str, tuple[str, ...]]  # Lanes after the junction, by exit
    phases: tuple[frozenset[int], ...]  # Links with green
    durations: tuple[int, ...] = field(default=())  # Written by the network tool

    @cached_property
    def conflicts(self) -> frozenset[tuple[int, int]]:
        """Pairs of links from different roads whose ways cross or merge."""
        by_index = {link.index: link for link in self.links}
        return frozenset(
            (min(link.index, foe), max(link.index, foe))
            for link in self.links
            for foe in link.foes
            if by_index[foe].approach != link.approach
        )

    @property
    def outer(self) -> list[Approach]:
        return [approach for approach in self.approaches.values() if not approach.inner]

    def describe_state(self, green: Iterable[int], amber: Iterable[int] = ()) -> str:
        """The signal in the letters of SUMO. A way with `g` gives way to another with green."""
        green, amber = set(green), set(amber)

        def choose(link: Link) -> str:
            if link.index in green:
                return "g" if link.yields & green else "G"
            return "y" if link.index in amber else "r"

        return "".join(choose(link) for link in self.links)

    def is_served(self, approach: str, phase: int) -> bool:
        return any(
            link.approach == approach and link.index in self.phases[phase] for link in self.links
        )

    def list_phases(self, approach: str) -> list[int]:
        return [p for p in range(len(self.phases)) if self.is_served(approach, p)]

    def get_shortest_green(self, phase: int, settings: SignalSettings) -> int:
        """Pedestrians cross the roads that have red during the whole phase."""
        crossings = [
            get_crossing_seconds(approach.crossing_m, settings)
            for approach in self.outer
            if not self.is_served(approach.edge, phase)
        ]
        return max([settings["shortest_green_s"], *crossings])


def find_conflicts(green: Iterable[int], junction: SignalJunction) -> list[tuple[int, int]]:
    chosen = set(green)
    return sorted(pair for pair in junction.conflicts if chosen.issuperset(pair))


def check_phases(junction: SignalJunction) -> None:
    for number, phase in enumerate(junction.phases):
        if found := find_conflicts(phase, junction):
            raise SimulationError(
                f"Phase {number + 1} of {junction.key} gives green to conflicting ways: {found}"
            )
    served = frozenset().union(*junction.phases)
    if len(junction.phases) < 2 or served != {link.index for link in junction.links}:
        raise SimulationError(f"The phases of {junction.key} do not serve every way")


def build_phases(links: Sequence[Link], volumes: Mapping[str, float]) -> list[frozenset[int]]:
    """Phases for a junction without a signal.

    Roads share a phase if none of their ways conflict. The busiest roads come first.
    """
    by_road: dict[str, list[Link]] = defaultdict(list)
    for link in links:
        by_road[link.approach].append(link)
    phases: list[list[Link]] = []
    for road in sorted(by_road, key=lambda name: (-volumes.get(name, 0), name)):
        for phase in phases:
            others = {link.index for link in phase}
            if not any(link.foes & others for link in by_road[road]):
                phase += by_road[road]
                break
        else:
            phases.append(list(by_road[road]))
    return [frozenset(link.index for link in phase) for phase in phases]


def clear_crossings(
    phase: frozenset[int], links: Sequence[Link], outer: Iterable[str]
) -> frozenset[int]:
    """Stop roads that have green for some of their ways only.

    Otherwise people could never cross such a road. Their lanes are shared with ways that have
    red, so the green is of little use. Roads between the parts of a junction stay as they are.
    """
    by_road: dict[str, set[int]] = defaultdict(set)
    for link in links:
        by_road[link.approach].add(link.index)
    partly = [by_road[road] for road in outer if not by_road[road] <= phase]
    return phase.difference(*partly)


# The network that SUMO reads


class SignalNetwork:
    """Signals, links and lanes of a SUMO network."""

    def __init__(self, path: Path) -> None:
        root = ET.parse(path).getroot()
        self.junctions = {item.attrib["id"]: item for item in root.iter("junction")}
        self.edges = {item.attrib["id"]: item for item in root.iter("edge")}
        self.programs = {item.attrib["id"]: item for item in root.iter("tlLogic")}
        self.lengths = {
            lane.attrib["id"]: float(lane.attrib["length"]) for lane in root.iter("lane")
        }
        self.outgoing: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.incoming: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.links: dict[str, list[dict[str, str]]] = defaultdict(list)
        for item in root.iter("connection"):
            row = dict(item.attrib)
            self.outgoing[row["from"]].append(row)
            self.incoming[row["to"]].append(row)
            if "tl" in row:
                self.links[row["tl"]].append(row)

    def list_signals(self) -> list[str]:
        """Signals, without the devices that hold up traffic where people cross."""
        return sorted(name for name in self.programs if not name.startswith(CROSSING_PREFIX))

    def list_nodes(self, signal: str) -> tuple[str, ...]:
        return tuple(sorted({self.edges[row["from"]].attrib["to"] for row in self.links[signal]}))

    def read_links(self, signal: str) -> tuple[Link, ...]:
        rows = {}
        for row in self.links[signal]:
            # The number of an inner lane is the place of the way at its junction.
            edge, lane = row["via"].rsplit("_", 1)
            node, first = edge[1:].rsplit("_", 1)
            rows[int(row["linkIndex"])] = (node, int(first) + int(lane), row)
        places = {(node, place): index for index, (node, place, _) in rows.items()}
        links = []
        for index, (node, place, row) in sorted(rows.items()):
            request = next(
                item
                for item in self.junctions[node].iter("request")
                if int(item.attrib["index"]) == place
            )
            foes, yields = (
                frozenset(
                    places[node, other]
                    for other, bit in enumerate(reversed(request.attrib[name]))
                    if bit == "1" and (node, other) in places
                )
                for name in ("foes", "response")
            )
            links.append(
                Link(index, row["from"], int(row["fromLane"]), row["to"], foes, yields)
            )
        if [link.index for link in links] != list(range(len(links))):
            raise SimulationError(f"The ways of signal {signal} are not numbered in order")
        return tuple(links)

    def read_phases(self, signal: str) -> list[tuple[frozenset[int], int]]:
        """Green phases of the program that the network tool wrote, with their seconds."""
        return [
            (
                frozenset(i for i, light in enumerate(item.attrib["state"]) if light in "Gg"),
                round(float(item.attrib["duration"])),
            )
            for item in self.programs[signal].iter("phase")
            if "y" not in item.attrib["state"]
        ]

    def get_lanes(self, edge: str) -> list[str]:
        return [lane.attrib["id"] for lane in self.edges[edge].iter("lane")]

    def get_length(self, edge: str) -> float:
        return self.lengths[self.get_lanes(edge)[0]]

    def follow(
        self, edge: str, reach: float, barriers: Iterable[str], upstream: bool
    ) -> dict[str, float]:
        """Lanes along the road up to a distance, with the distance from their end to the edge.

        The way goes straight on over small junctions and crossings, and ends at `barriers`,
        which are the junctions with a signal.
        """
        lanes, distance, current = {}, 0.0, edge
        barriers, seen = set(barriers), {edge}
        while True:
            lanes |= dict.fromkeys(self.get_lanes(current), distance)
            distance += self.get_length(current)
            node = self.edges[current].attrib["from" if upstream else "to"]
            if distance >= reach or node in barriers:
                return lanes
            rows = (self.incoming if upstream else self.outgoing)[current]
            side = "from" if upstream else "to"
            ways = [r for r in rows if r["dir"] == "s" and not r[side].startswith(":")]
            ways = [row for row in ways if row[side] not in seen and "via" in row]
            if not ways:
                return lanes
            following = max(ways, key=lambda row: (len(self.get_lanes(row[side])), row[side]))
            inner = [row["via"] for row in ways if row[side] == following[side]]
            lanes |= dict.fromkeys(inner, distance)
            distance += self.lengths[inner[0]]
            current = following[side]
            seen.add(current)

    def find_opposite(self, edge: str) -> str | None:
        name = edge[1:] if edge.startswith("-") else f"-{edge}"
        start, end = (self.edges[edge].attrib[side] for side in ("from", "to"))
        if name in self.edges:
            other = self.edges[name].attrib
            if (other["from"], other["to"]) == (end, start):
                return name
        return None

    def read_junction(
        self,
        chosen: ChosenJunction,
        settings: SignalSettings,
        barriers: Iterable[str],
        names: Mapping[str, str],
        volumes: Mapping[str, float],
        segments: Mapping[str, int | None],
    ) -> SignalJunction:
        if chosen.signal not in self.links:
            raise SimulationError(f"The network has no signal {chosen.signal}")
        nodes, links = self.list_nodes(chosen.signal), self.read_links(chosen.signal)
        approaches = {}
        for edge in dict.fromkeys(link.approach for link in links):
            inner = self.edges[edge].attrib["from"] in nodes
            opposite = self.find_opposite(edge)
            count = len(self.get_lanes(edge))
            both = count + (len(self.get_lanes(opposite)) if opposite else 0)
            approaches[edge] = Approach(
                edge=edge,
                name=names.get(edge) or "Road without a name",
                lane_count=count,
                crossing_m=both * LANE_WIDTH_M,
                inner=inner,
                lanes=self.follow(edge, settings["reach_m"], {*nodes, *barriers}, True),
                segment_id=segments.get(edge),
            )
        exits = {
            edge: tuple(self.follow(edge, settings["reach_m"], {*nodes, *barriers}, False))
            for edge in dict.fromkeys(link.exit for link in links)
        }
        if chosen.kind == HYPOTHETICAL:
            phases, durations = build_phases(links, volumes), []
        else:
            program = self.read_phases(chosen.signal)
            outer = [edge for edge, approach in approaches.items() if not approach.inner]
            phases = [clear_crossings(green, links, outer) for green, _ in program]
            durations = [seconds for _, seconds in program]
            conflicts = {(link.index, foe) for link in links for foe in link.foes}
            roads = {link.index: link.approach for link in links}
            if any(
                roads[a] != roads[b] and a in green and b in green
                for green in phases
                for a, b in conflicts
            ):
                # The tool lets turning traffic give way to oncoming traffic. Here, conflicting
                # ways never share a phase, so the roads get phases of their own.
                phases = build_phases(links, volumes)
                durations = [max(durations)] * len(phases)
        junction = SignalJunction(
            key=chosen.key,
            signal=chosen.signal,
            kind=chosen.kind,
            nodes=nodes,
            links=links,
            approaches=approaches,
            exits=exits,
            phases=tuple(phases),
            durations=tuple(durations),
        )
        check_phases(junction)
        return junction


def name_roads(matcher: Matcher) -> tuple[dict[str, str], dict[str, int | None]]:
    """Name and segment of every edge."""
    segments = {name: match.segment for name, match in matcher.matches.items()}
    names = {
        name: matcher.segments[number].name or ""
        for name, number in segments.items()
        if number is not None
    }
    return names, segments


def list_inventory(matcher: Matcher, network: SignalNetwork, crossings: Sequence[Any]) -> dict:
    """Every signal in the study area. Mapped signals are kept apart from guessed ones."""
    names, _ = name_roads(matcher)
    mapped = {
        str(point.junction_id): point
        for point in matcher.study.points
        if point.kind == "traffic_signals" and point.junction_id is not None
    }
    signals = []
    for signal in network.list_signals():
        nodes = network.list_nodes(signal)
        points = [mapped[node] for node in nodes if node in mapped]
        x, y = (
            sum(float(network.junctions[node].attrib[axis]) for node in nodes) / len(nodes)
            for axis in ("x", "y")
        )
        longitude, latitude = matcher.projection.to_degrees(x, y)
        roads = {names.get(row["from"]) for row in network.links[signal]}
        signals.append(
            {
                "signal": signal,
                "kind": MAPPED if points else GUESSED,
                "mapped_points": len(points),
                "longitude": round(longitude, 6),
                "latitude": round(latitude, 6),
                "roads": sorted(roads - {None, ""}),
            }
        )
    return {
        "signals": signals,
        "crossings": len(crossings),
        "mapped_crossings": sum(1 for crossing in crossings if crossing["mapped"]),
    }
