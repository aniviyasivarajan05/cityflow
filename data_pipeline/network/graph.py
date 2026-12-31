"""Turns OpenStreetMap ways into a directed graph of junctions and road segments."""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import igraph
import numpy as np

from data_pipeline.network.attributes import (
    Attributes,
    Tags,
    find_exclusion,
    read_attributes,
    read_level,
)

Point = tuple[float, float]  # Longitude and latitude

# An OpenStreetMap point belongs to one junction, except where roads pass at different
# levels. The factor leaves room for one number per level.
LEVELS_PER_POINT = 10
SEGMENTS_PER_WAY = 1000

WGS84_AXIS_M = 6378137.0
WGS84_ECCENTRICITY = 0.00669437999014


@dataclass
class Junction:
    """A point where segments meet or end. `kind` describes which."""

    id: int
    osm_node_id: int
    longitude: float
    latitude: float
    # junction, dead_end, connector (only the attributes change) or boundary
    kind: str = "connector"
    # Number of segment ends that meet here
    degree: int = 0
    name: str | None = None
    roads: list[str] = field(default_factory=list)
    routable: bool = False
    betweenness: float | None = None
    importance_rank: int | None = None


@dataclass
class Segment:
    """A road between two junctions. One-way traffic runs from start to end."""

    id: int
    osm_way_id: int
    start: int
    end: int
    points: list[Point]
    length_m: float
    attributes: Attributes
    level: int
    routable: bool = False

    @property
    def travel_seconds(self) -> float:
        """Time at the speed limit, without junctions, signals or other traffic."""
        return self.length_m / (self.attributes.speed_kmh / 3.6)


@dataclass
class Network:
    junctions: dict[int, Junction]
    segments: list[Segment]
    # Number and length in metres of the roads left out, by reason
    left_out: dict[str, tuple[int, float]]


@dataclass(frozen=True)
class Area:
    longitude: float
    latitude: float
    radius_m: float

    def contains(self, points: list[Point]) -> bool:
        """Whether any part of a line is inside the radius."""
        x, y = self.project(points)
        if len(points) == 1:
            return bool(math.hypot(x[0], y[0]) <= self.radius_m)
        # Closest point of each straight part to the centre
        dx, dy = np.diff(x), np.diff(y)
        squares = np.maximum(dx**2 + dy**2, 1e-12)
        along = np.clip(-(x[:-1] * dx + y[:-1] * dy) / squares, 0, 1)
        nearest = np.hypot(x[:-1] + along * dx, y[:-1] + along * dy)
        return bool(nearest.min() <= self.radius_m)

    def project(self, points: list[Point]) -> tuple[np.ndarray, np.ndarray]:
        """Metres east and north of the centre."""
        longitudes, latitudes = np.array(points).T
        east, north = get_degree_lengths(self.latitude)
        return (longitudes - self.longitude) * east, (latitudes - self.latitude) * north


def get_degree_lengths(latitude: float) -> tuple[float, float]:
    """Metres per degree of longitude and latitude on the WGS 84 ellipsoid."""
    angle = math.radians(latitude)
    root = math.sqrt(1 - WGS84_ECCENTRICITY * math.sin(angle) ** 2)
    east = math.radians(1) * math.cos(angle) * WGS84_AXIS_M / root
    north = math.radians(1) * WGS84_AXIS_M * (1 - WGS84_ECCENTRICITY) / root**3
    return east, north


def measure(points: list[Point]) -> float:
    """Length in metres. The points are close, so the ellipsoid is flat between them."""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        east, north = get_degree_lengths((y1 + y2) / 2)
        total += math.hypot((x2 - x1) * east, (y2 - y1) * north)
    return total


@dataclass
class Way:
    id: int
    points: list[int]
    tags: Tags
    level: int


def read_ways(
    elements: Iterable[dict[str, Any]],
) -> tuple[list[Way], dict[int, dict[str, Any]], dict[str, tuple[int, float]]]:
    """Return usable ways, all points, and what was left out by reason."""
    elements = list(elements)
    points = {item["id"]: item for item in elements if item["type"] == "node"}
    ways: list[Way] = []
    left_out: dict[str, tuple[int, float]] = {}
    for item in sorted(
        (item for item in elements if item["type"] == "way"), key=lambda item: item["id"]
    ):
        known = [node for node in item["nodes"] if node in points]
        nodes = [node for index, node in enumerate(known) if index == 0 or node != known[index - 1]]
        reason = (
            "fewer than two points" if len(nodes) < 2 else find_exclusion(item["tags"])
        )
        if reason:
            count, length = left_out.get(reason, (0, 0.0))
            line = [(points[n]["lon"], points[n]["lat"]) for n in nodes]
            left_out[reason] = (count + 1, length + measure(line))
            continue
        ways.append(Way(item["id"], nodes, item["tags"], read_level(item["tags"])))
    return ways, points, left_out


def separate_levels(ways: list[Way]) -> dict[tuple[int, int], int]:
    """Give each point and level a junction number.

    Roads at different levels meet where one of them ends, as at the end of a bridge. A
    shared point where every road only passes through is a crossing without a connection.
    """
    levels: dict[int, set[int]] = defaultdict(set)
    ends: set[int] = set()
    for way in ways:
        for node in way.points:
            levels[node].add(way.level)
        if way.points[0] != way.points[-1]:
            ends.update((way.points[0], way.points[-1]))
    return {
        (node, level): node * LEVELS_PER_POINT + (0 if node in ends else index)
        for node, found in levels.items()
        for index, level in enumerate(sorted(found))
    }


def split_ways(ways: list[Way], points: dict[int, dict[str, Any]]) -> list[Segment]:
    """Cut every way where another road touches it."""
    numbers = separate_levels(ways)
    uses = Counter(
        numbers[node, way.level]
        for way in ways
        # The first and last point of a closed way are the same place.
        for node in (way.points[:-1] if way.points[0] == way.points[-1] else way.points)
    )
    segments = []
    for way in ways:
        nodes = way.points
        ids = [numbers[node, way.level] for node in nodes]
        if ids[0] == ids[-1] and uses[ids[0]] == 1:
            # A roundabout may be drawn from any point. Start where a road joins it.
            start = next((i for i, number in enumerate(ids) if uses[number] > 1), 0)
            nodes = nodes[start:-1] + nodes[: start + 1]
            ids = ids[start:-1] + ids[: start + 1]
        attributes = read_attributes(way.tags)
        cuts = [
            index
            for index, number in enumerate(ids)
            if index in (0, len(ids) - 1) or uses[number] > 1
        ]
        for sequence, (first, last) in enumerate(zip(cuts, cuts[1:])):
            line = [(points[n]["lon"], points[n]["lat"]) for n in nodes[first : last + 1]]
            start, end = ids[first], ids[last]
            if attributes.reversed:
                line, start, end = line[::-1], end, start
            segments.append(
                Segment(
                    id=way.id * SEGMENTS_PER_WAY + sequence,
                    osm_way_id=way.id,
                    start=start,
                    end=end,
                    points=line,
                    length_m=measure(line),
                    attributes=attributes,
                    level=way.level,
                )
            )
    return segments


def describe_junctions(
    segments: list[Segment], points: dict[int, dict[str, Any]], area: Area
) -> dict[int, Junction]:
    meeting: dict[int, list[Segment]] = defaultdict(list)
    for segment in segments:
        meeting[segment.start].append(segment)
        meeting[segment.end].append(segment)
    junctions = {}
    for number, ends in meeting.items():
        point = points[number // LEVELS_PER_POINT]
        location = (point["lon"], point["lat"])
        if not area.contains([location]):
            # Roads further out are not in the extract, so nothing is known about them.
            kind = "boundary"
        else:
            kind = {1: "dead_end", 2: "connector"}.get(len(ends), "junction")
        tags = point.get("tags", {})
        roundabouts = {
            s.attributes.name for s in ends if s.attributes.roundabout and s.attributes.name
        }
        named = tags.get("name") if "junction" in tags else None
        roads = Counter(
            s.attributes.name or s.attributes.ref
            for s in ends
            if s.attributes.name or s.attributes.ref
        )
        junctions[number] = Junction(
            id=number,
            osm_node_id=point["id"],
            longitude=location[0],
            latitude=location[1],
            kind=kind,
            degree=len(ends),
            name=named or min(roundabouts, default=None),
            roads=sorted(roads),
        )
    return junctions


def get_edges(segments: Iterable[Segment]) -> list[tuple[int, int, float]]:
    """One edge per direction of travel, weighted by free-flow travel time."""
    edges = []
    for segment in segments:
        seconds = segment.travel_seconds
        edges.append((segment.start, segment.end, seconds))
        if not segment.attributes.oneway:
            edges.append((segment.end, segment.start, seconds))
    return edges


def build_igraph(
    junctions: Iterable[int], segments: Iterable[Segment]
) -> tuple[igraph.Graph, list[int]]:
    numbers = sorted(junctions)
    position = {number: index for index, number in enumerate(numbers)}
    edges = get_edges(segments)
    graph = igraph.Graph(
        n=len(numbers),
        edges=[(position[start], position[end]) for start, end, _ in edges],
        directed=True,
    )
    graph.es["seconds"] = [seconds for _, _, seconds in edges]
    return graph, numbers


def mark_routable(network: Network) -> list[set[int]]:
    """Mark the largest part in which every place can be reached from every other.

    Returns the junctions of all strongly connected parts, largest first.
    """
    graph, numbers = build_igraph(network.junctions, network.segments)
    parts = [
        {numbers[index] for index in part}
        for part in graph.connected_components(mode="strong")
    ]
    parts.sort(key=lambda part: (-len(part), min(part)))
    main = parts[0] if parts else set()
    for number, junction in network.junctions.items():
        junction.routable = number in main
    for segment in network.segments:
        segment.routable = segment.start in main and segment.end in main
    return parts


def build_network(elements: Iterable[dict[str, Any]], area: Area) -> Network:
    ways, points, left_out = read_ways(elements)
    segments = split_ways(ways, points)
    # Ways reach beyond the radius. Parts that are completely outside are not needed.
    inside = [segment for segment in segments if area.contains(segment.points)]
    network = Network(describe_junctions(inside, points, area), inside, left_out)
    mark_routable(network)
    return network


