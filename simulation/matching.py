"""Assigns the edges of a SUMO network to stored road segments and checks the network.

An edge is matched only if its number, its direction and its shape agree with the segment.
Everything else stays unmatched and is reported.
"""

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import shapely

from simulation.errors import SimulationError
from simulation.network import StudyArea, find_restricted_segments, measure_turn

EDGE_NUMBER = re.compile(r"(-?)(\d+)(?:#\d+)?")
# Greatest distance between an edge and its segment. Ends may move further, because
# neighbouring junctions are joined into one.
SHAPE_TOLERANCE_M = 2.0
END_TOLERANCE_M = 40.0
LENGTH_TOLERANCE = 0.02
# Shorter edges do not show on which side of the road traffic drives.
SIDE_LENGTH_M = 20
SIGNAL_DISTANCE_M = 30
TURNING_BACK_DEGREES = 130


@dataclass(frozen=True)
class Edge:
    id: str
    start: str
    end: str
    origin: str | None  # Number of the road in the input, as kept by netconvert
    lanes: int
    speed_kmh: float
    length_m: float
    vehicle_classes: frozenset[str]
    shape: np.ndarray  # Middle of the road in metres
    lane_shape: np.ndarray  # Middle of the outermost lane


@dataclass(frozen=True)
class SumoJunction:
    id: str
    kind: str
    x: float
    y: float


@dataclass
class SumoNetwork:
    edges: dict[str, Edge]
    junctions: dict[str, SumoJunction]
    # Edges that follow an edge
    connections: dict[str, set[str]]
    # Classes that may take a turn, where the converter closed it to others. It keeps large
    # vehicles out of tight turns.
    turn_limits: dict[tuple[str, str], frozenset[str]] = field(default_factory=dict)
    roundabouts: list[list[str]] = field(default_factory=list)
    lefthand: bool = False

    def find_junction(self, lane: str) -> str:
        """The junction to which a lane belongs or leads."""
        edge = lane.rsplit("_", 1)[0]
        if lane.startswith(":"):
            return edge[1:].rsplit("_", 1)[0]
        return self.edges[edge].end

    def list_following(self, edge: str, vehicle_class: str) -> list[str]:
        """Edges onto which a vehicle of this class can turn."""
        return [
            name
            for name in sorted(self.connections.get(edge, ()))
            if vehicle_class in self.edges[name].vehicle_classes
            and vehicle_class in self.turn_limits.get((edge, name), {vehicle_class})
        ]


@dataclass(frozen=True)
class Match:
    edge: str
    segment: int | None
    backward: bool
    reason: str | None  # Why there is no match


def read_shape(text: str) -> np.ndarray:
    return np.array([[float(v) for v in point.split(",")[:2]] for point in text.split()])


def read_edge(item: ET.Element, junctions: dict[str, SumoJunction]) -> Edge:
    lanes = item.findall("lane")
    ends = [junctions[item.attrib[name]] for name in ("from", "to")]
    shape = (
        read_shape(item.attrib["shape"])
        if "shape" in item.attrib
        else np.array([[end.x, end.y] for end in ends])
    )
    origin = item.find("lane/param[@key='origId']")
    return Edge(
        id=item.attrib["id"],
        start=item.attrib["from"],
        end=item.attrib["to"],
        origin=None if origin is None else origin.attrib["value"],
        lanes=len(lanes),
        speed_kmh=float(lanes[0].attrib["speed"]) * 3.6,
        length_m=float(lanes[0].attrib["length"]),
        vehicle_classes=frozenset(lanes[0].attrib.get("allow", "").split()),
        shape=shape,
        lane_shape=read_shape(lanes[0].attrib["shape"]),
    )


def read_limit(connection: ET.Element, edge: Edge) -> frozenset[str] | None:
    """Vehicle classes that may use a connection, or None if it is open to all."""
    if "allow" in connection.attrib:
        return frozenset(connection.attrib["allow"].split())
    if "disallow" in connection.attrib:
        return edge.vehicle_classes - set(connection.attrib["disallow"].split())
    return None


def read_network(path: Path) -> SumoNetwork:
    root = ET.parse(path).getroot()
    junctions = {
        item.attrib["id"]: SumoJunction(
            item.attrib["id"],
            item.attrib["type"],
            float(item.attrib["x"]),
            float(item.attrib["y"]),
        )
        for item in root.iter("junction")
        if item.attrib["type"] != "internal"
    }
    edges = {
        item.attrib["id"]: read_edge(item, junctions)
        for item in root.iter("edge")
        if "function" not in item.attrib
    }
    connections: dict[str, set[str]] = defaultdict(set)
    # A turn can lead over several lanes. It is limited if every one of them is.
    lanes: dict[tuple[str, str], list[frozenset[str] | None]] = defaultdict(list)
    for item in root.iter("connection"):
        turn = item.attrib["from"], item.attrib["to"]
        if turn[0] in edges:
            connections[turn[0]].add(turn[1])
            lanes[turn].append(read_limit(item, edges[turn[0]]))
    limits = {
        turn: frozenset().union(*classes)
        for turn, classes in lanes.items()
        if all(allowed is not None for allowed in classes)
    }
    return SumoNetwork(
        edges=edges,
        junctions=junctions,
        connections=connections,
        turn_limits=limits,
        roundabouts=[item.attrib["edges"].split() for item in root.iter("roundabout")],
        lefthand=root.attrib.get("lefthand") == "true",
    )


class Projection:
    """Converts degrees to the metres of a SUMO network.

    The conversion is fitted to the junctions that kept their number. Within a few
    kilometres it differs from the exact projection by centimetres.
    """

    def __init__(self, study: StudyArea, network: SumoNetwork) -> None:
        places = {}
        for segment in study.segments:
            places[str(segment.start)] = segment.points[0]
            places[str(segment.end)] = segment.points[-1]
        known = [name for name in places if name in network.junctions]
        if len(known) < 3:
            raise SimulationError("Too few junctions kept their number to compare the shapes")
        degrees = np.array([places[name] for name in known])
        metres = np.array([[network.junctions[n].x, network.junctions[n].y] for n in known])
        self.origin = degrees.mean(axis=0)
        design = np.column_stack([degrees - self.origin, np.ones(len(known))])
        self.factors = np.linalg.lstsq(design, metres, rcond=None)[0]
        self.error_m = float(np.hypot(*(design @ self.factors - metres).T).max())

    def to_metres(self, degrees: np.ndarray) -> np.ndarray:
        points = np.asarray(degrees, dtype=float) - self.origin
        return points @ self.factors[:2] + self.factors[2]

    def to_degrees(self, x: float, y: float) -> tuple[float, float]:
        point = np.linalg.solve(self.factors[:2].T, np.array([x, y]) - self.factors[2])
        longitude, latitude = point + self.origin
        return float(longitude), float(latitude)


def runs_along(shape: np.ndarray, line: shapely.LineString, backward: bool) -> bool:
    """Whether most of an edge follows its segment in the expected direction."""
    parts = shapely.linestrings(np.stack([shape[:-1], shape[1:]], axis=1))
    lengths = shapely.length(parts)
    # The middle of each part has one position only, also on a road that ends where it starts.
    middles = shapely.line_interpolate_point(parts, 0.5, normalized=True)
    positions = shapely.line_locate_point(line, middles)
    reach = np.minimum(lengths / 4, 1)
    ahead = shapely.line_interpolate_point(line, np.minimum(positions + reach, line.length))
    behind = shapely.line_interpolate_point(line, np.maximum(positions - reach, 0))
    along = shapely.get_coordinates(ahead) - shapely.get_coordinates(behind)
    agreement = ((shape[1:] - shape[:-1]) * along).sum(axis=1) * (-1 if backward else 1)
    return bool(lengths[agreement > 0].sum() > lengths.sum() / 2)


class Matcher:
    def __init__(self, study: StudyArea, network: SumoNetwork) -> None:
        self.study, self.network = study, network
        self.projection = Projection(study, network)
        self.segments = {segment.id: segment for segment in study.segments}
        self.lines = {
            segment.id: shapely.LineString(self.projection.to_metres(np.array(segment.points)))
            for segment in study.segments
        }

    @cached_property
    def matches(self) -> dict[str, Match]:
        return {name: self.match(edge) for name, edge in self.network.edges.items()}

    @cached_property
    def by_segment(self) -> dict[int, list[Match]]:
        found: dict[int, list[Match]] = defaultdict(list)
        for match in self.matches.values():
            if match.segment is not None:
                found[match.segment].append(match)
        return found

    @cached_property
    def refused(self) -> dict[int, str]:
        """Segments with an edge under their number that does not agree, and the reason."""
        return {
            int(parts[2]) // 10: match.reason
            for match in self.matches.values()
            if match.reason and (parts := EDGE_NUMBER.fullmatch(match.edge))
        }

    def match(self, edge: Edge) -> Match:
        parts = EDGE_NUMBER.fullmatch(edge.id)
        if not parts:
            return Match(edge.id, None, False, "the edge has no road number")
        backward, number = bool(parts[1]), int(parts[2])

        def refuse(reason: str) -> Match:
            return Match(edge.id, None, backward, reason)

        if edge.origin != str(number):
            return refuse("the edge combines several roads")
        segment = self.segments.get(number // 10)
        if segment is None:
            return refuse("there is no segment with this number")
        if segment.oneway and backward:
            return refuse("the segment is one-way in the other direction")
        problem = self.compare_shapes(edge, segment.id, backward)
        return refuse(problem) if problem else Match(edge.id, segment.id, backward, None)

    def compare_shapes(self, edge: Edge, segment: int, backward: bool) -> str | None:
        line = self.lines[segment]
        distances = shapely.distance(line, shapely.points(edge.shape))
        if distances[1:-1].max(initial=0) > SHAPE_TOLERANCE_M:
            return "the shape differs"
        if distances[[0, -1]].max() > END_TOLERANCE_M:
            return "an end is too far away"
        length = shapely.length(shapely.linestrings(edge.shape))
        moved = distances[[0, -1]].sum()
        if length > line.length * (1 + LENGTH_TOLERANCE) + moved + 1:
            return "the edge is longer than the segment"
        return None if runs_along(edge.shape, line, backward) else "the direction differs"

    def is_complete(self, segment_id: int) -> bool:
        """Whether every permitted direction of a segment has an edge and none was refused."""
        if segment_id in self.refused:
            return False
        directions = {match.backward for match in self.by_segment.get(segment_id, [])}
        needed = {False} if self.segments[segment_id].oneway else {False, True}
        return directions == needed

    def explain(self, segment_id: int) -> str:
        """Why a segment has no edge, as far as the network tells."""
        if segment_id in self.refused:
            return self.refused[segment_id]
        segment = self.segments[segment_id]
        ends = [str(node) in self.network.junctions for node in (segment.start, segment.end)]
        return "inside a joined junction" if not any(ends) else "no edge was built"

    def summarise(self) -> dict:
        complete = [s for s in self.study.segments if self.is_complete(s.id)]
        reasons: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
        for segment in self.study.segments:
            if not self.is_complete(segment.id):
                entry = reasons[self.explain(segment.id)]
                entry[0] += 1
                entry[1] += segment.length_m
        length = sum(segment.length_m for segment in complete)
        return {
            "segments": len(self.study.segments),
            "length_km": self.study.length_m / 1000,
            "matched_segments": len(complete),
            "matched_length_km": length / 1000,
            "matched_length_share": length / self.study.length_m,
            "edges": len(self.network.edges),
            "matched_edges": sum(m.segment is not None for m in self.matches.values()),
            "unmatched": {
                reason: {"segments": count, "length_km": total / 1000}
                for reason, (count, total) in sorted(reasons.items())
            },
            "projection_error_m": self.projection.error_m,
        }


def check_driving_side(network: SumoNetwork) -> dict[str, int]:
    """Count the two-way roads on which the lanes are left or right of the middle."""
    sides: Counter[str] = Counter()
    for edge in network.edges.values():
        opposite = edge.id[1:] if edge.id.startswith("-") else f"-{edge.id}"
        if opposite not in network.edges or edge.length_m < SIDE_LENGTH_M:
            continue
        middle, lane = shapely.LineString(edge.shape), shapely.LineString(edge.lane_shape)
        turns = []
        for share in (0.1, 0.3, 0.5, 0.7, 0.9):
            point = lane.interpolate(share, normalized=True)
            position = middle.project(point)
            # A lane can begin before the middle line and end after it.
            if not 1 <= position <= middle.length - 1:
                continue
            before, after = (middle.interpolate(position + step) for step in (-1, 1))
            turns.append(
                (after.x - before.x) * (point.y - before.y)
                - (after.y - before.y) * (point.x - before.x)
            )
        if turns:
            sides["left" if min(turns) > 0 else "right"] += 1
    return {"left": sides["left"], "right": sides["right"]}


def list_ring(network: SumoNetwork, matcher: Matcher, name: str) -> list[str]:
    """The edges of a ring in the direction of traffic, or an empty list if it is open."""
    named = {
        match.edge
        for match in matcher.matches.values()
        if match.segment is not None
        and matcher.segments[match.segment].name == name
        and matcher.segments[match.segment].roundabout
    }
    following = {
        edge: next((n for n in sorted(network.connections[edge]) if n in named), None)
        for edge in named
    }
    ring: list[str] = []
    current = min(named, default=None)
    while current is not None and current not in ring:
        ring.append(current)
        current = following[current]
    return ring if ring and current == ring[0] else []


def check_ring(network: SumoNetwork, matcher: Matcher, name: str) -> dict:
    ring = list_ring(network, matcher, name)
    closed = bool(ring)
    points = [point for edge in ring for point in network.edges[edge].shape[:-1]]
    area = measure_turn(np.array(points)) if closed else 0.0
    return {
        "name": name,
        "edges": len(ring),
        "closed": closed,
        "clockwise": closed and area < 0,
        "length_m": sum(network.edges[edge].length_m for edge in ring),
    }


def check_turns(network: SumoNetwork, matcher: Matcher) -> dict:
    """Compare the turns with the rules of the route planner."""
    study = matcher.study
    applied = broken = 0
    forbidden = set()
    for rule in study.restrictions:
        if (members := find_restricted_segments(study, rule)) is None:
            continue
        start, end = (
            {
                match.edge
                for match in matcher.by_segment.get(number, [])
                if meets(matcher, match, rule.junction_id, arriving)
            }
            for number, arriving in zip(members, (True, False), strict=True)
        )
        pairs = {(a, b) for a in start for b in end}
        if not rule.kind.startswith("no_"):
            pairs = {(a, b) for a in start for b in network.connections[a]} - pairs
        forbidden |= pairs
        applied += 1
        broken += any(b in network.connections[a] for a, b in pairs)

    leaving: dict[str, list[str]] = defaultdict(list)
    for edge in network.edges.values():
        leaving[edge.start].append(edge.id)
    permitted = 0
    missing: Counter[str] = Counter()
    for edge in network.edges.values():
        for option in leaving[edge.end]:
            back = option.lstrip("-") == edge.id.lstrip("-")
            if back or (edge.id, option) in forbidden:
                continue
            permitted += 1
            if option not in network.connections[edge.id]:
                missing[describe_turn(matcher, edge, network.edges[option])] += 1
    return {
        "restrictions": applied,
        "restrictions_broken": broken,
        "permitted_turns": permitted,
        # Turning round between two carriageways
        "missing_turning_back": missing["turning back"],
        # The roads meet only because several junctions were joined.
        "missing_in_joined_junctions": missing["joined junction"],
        "missing_turns": missing["turn"],
    }


def describe_turn(matcher: Matcher, start: Edge, end: Edge) -> str:
    before = start.shape[-1] - start.shape[-2]
    after = end.shape[1] - end.shape[0]
    cross = before[0] * after[1] - before[1] * after[0]
    if abs(np.degrees(np.arctan2(cross, before @ after))) > TURNING_BACK_DEGREES:
        return "turning back"
    first, second = matcher.matches[start.id], matcher.matches[end.id]
    if first.segment is None or second.segment is None:
        return "joined junction"
    segment = matcher.segments[first.segment]
    junction = segment.start if first.backward else segment.end
    return "turn" if meets(matcher, second, junction, arriving=False) else "joined junction"


def meets(matcher: Matcher, match: Match, junction: int, arriving: bool) -> bool:
    """Whether an edge arrives at, or leaves, a junction of the stored network."""
    segment = matcher.segments[match.segment]
    start, end = segment.start, segment.end
    if match.backward:
        start, end = end, start
    return (end if arriving else start) == junction


def list_guessed_junctions(network: SumoNetwork, matcher: Matcher) -> list[dict]:
    """Junctions at which the lanes or the signals rest on a guess of the converter.

    Signals are built only where OpenStreetMap maps them, but their plan is always a guess.
    The turns from each lane are guessed wherever no lane markings are mapped.
    """
    signals = matcher.projection.to_metres(
        np.array([p.location for p in matcher.study.points if p.kind == "traffic_signals"])
        if any(p.kind == "traffic_signals" for p in matcher.study.points)
        else np.empty((0, 2))
    )
    approaches: dict[str, list[Edge]] = defaultdict(list)
    roads: dict[str, set[int]] = defaultdict(set)
    for edge in network.edges.values():
        approaches[edge.end].append(edge)
        segment = matcher.matches[edge.id].segment
        if segment is not None:
            roads[edge.end].add(segment)
            roads[edge.start].add(segment)
    result = []
    for name, junction in sorted(network.junctions.items()):
        meeting = [matcher.segments[number] for number in sorted(roads[name])]
        if len(meeting) < 3:
            continue
        assumed = sum(segment.lanes_assumed for segment in meeting)
        marked = all(s.osm_way_id in matcher.study.lane_tags for s in meeting)
        controlled = junction.kind.startswith("traffic_light")
        if not (controlled or assumed or not marked):
            continue
        mapped = bool(
            len(signals)
            and np.hypot(*(signals - [junction.x, junction.y]).T).min() <= SIGNAL_DISTANCE_M
        )
        longitude, latitude = matcher.projection.to_degrees(junction.x, junction.y)
        result.append(
            {
                "junction": name,
                "longitude": round(longitude, 6),
                "latitude": round(latitude, 6),
                "roads": ", ".join(sorted({s.name for s in meeting if s.name})),
                "main_road": any(
                    s.road_class.startswith(("trunk", "primary", "secondary")) for s in meeting
                ),
                "approaches": len(approaches[name]),
                "roads_with_assumed_lanes": assumed,
                "turn_lanes_guessed": not marked,
                "signals": controlled,
                "signal_position_mapped": controlled and mapped,
                "signal_plan_guessed": controlled,
            }
        )
    return result
