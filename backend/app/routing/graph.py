"""The road network in memory, as directed arcs and the turns between them.

A piece is a part of a road between two nodes. It has two arcs, one per direction, with
the numbers 2 * piece and 2 * piece + 1. Searches run from arc to arc instead of from
node to node, so that a turn can be forbidden or cost time.
"""

import math
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
import shapely
import shapely.ops
from shapely import STRtree

from app.routing.delays import get_turn_seconds

type Turn = tuple[int, float]  # The next arc and the seconds lost before it

WGS84_AXIS_M = 6378137.0
WGS84_ECCENTRICITY = 0.00669437999014
# Directions are measured over this distance, because the last metres before a junction
# are often drawn at an angle.
BEARING_LENGTH_M = 15


@dataclass(frozen=True)
class SegmentData:
    """A road segment as stored. One-way traffic runs from start to end."""

    id: int
    osm_way_id: int
    start: int
    end: int
    name: str | None
    ref: str | None
    road_class: str
    oneway: bool
    roundabout: bool
    speed_kmh: float
    speed_assumed: bool
    length_m: float
    path: shapely.LineString  # Longitude and latitude


@dataclass(frozen=True)
class PointData:
    """A gate or signal. It is within a segment if there is a segment number."""

    kind: str
    access: str | None
    junction_id: int | None
    segment_id: int | None
    longitude: float
    latitude: float


@dataclass(frozen=True)
class RestrictionData:
    kind: str
    junction_id: int
    from_way_id: int
    to_way_id: int


@dataclass(frozen=True)
class NetworkData:
    longitude: float
    latitude: float
    segments: Sequence[SegmentData]
    boundary: frozenset[int] = frozenset()
    points: Sequence[PointData] = ()
    restrictions: Sequence[RestrictionData] = ()


@dataclass
class Node:
    x: float
    y: float
    # Traffic can turn round here, as nothing else is possible
    boundary: bool = False
    gate: str | None = None
    signal: bool = False


@dataclass(frozen=True, slots=True)
class Piece:
    segment: int  # Position in the list of segments
    start: int
    end: int
    from_m: float
    length_m: float


@dataclass(frozen=True)
class Snap:
    """The nearest point on a road."""

    piece: int
    offset_m: float  # From the start of the piece
    longitude: float
    latitude: float
    distance_m: float


class Projection:
    """Metres east and north of the centre. Exact enough for a city."""

    def __init__(self, longitude: float, latitude: float) -> None:
        angle = math.radians(latitude)
        root = math.sqrt(1 - WGS84_ECCENTRICITY * math.sin(angle) ** 2)
        self.origin = np.array([longitude, latitude])
        self.scale = np.array(
            [
                math.radians(1) * math.cos(angle) * WGS84_AXIS_M / root,
                math.radians(1) * WGS84_AXIS_M * (1 - WGS84_ECCENTRICITY) / root**3,
            ]
        )

    def to_metres(self, coordinates: np.ndarray) -> np.ndarray:
        return (coordinates - self.origin) * self.scale

    def to_degrees(self, coordinates: np.ndarray) -> np.ndarray:
        return coordinates / self.scale + self.origin

    def project(self, longitude: float, latitude: float) -> tuple[float, float]:
        x, y = self.to_metres(np.array([longitude, latitude]))
        return float(x), float(y)


@dataclass
class RoadGraph:
    projection: Projection
    segments: list[SegmentData]
    nodes: list[Node]
    pieces: list[Piece]
    lines: np.ndarray  # The shape of each piece in metres
    turns: list[Sequence[Turn]]
    allowed: list[bool]  # By arc. False against the direction of a one-way road
    # Bearings in degrees when leaving the start and when reaching the end of each arc
    leaving: list[float]
    arriving: list[float]
    # Lowest ratio of the true length of a road and its length in the projection
    straightness: float
    pieces_by_segment: dict[int, list[int]] = field(default_factory=dict)

    @cached_property
    def tree(self) -> STRtree:
        return STRtree(self.lines)

    @property
    def arc_count(self) -> int:
        return sum(self.allowed)

    @property
    def turn_count(self) -> int:
        return sum(map(len, self.turns))

    def get_end(self, arc: int) -> int:
        piece = self.pieces[arc >> 1]
        return piece.start if arc & 1 else piece.end

    def get_start(self, arc: int) -> int:
        return self.get_end(arc ^ 1)

    def get_segment(self, arc: int) -> SegmentData:
        return self.segments[self.pieces[arc >> 1].segment]

    def snap(self, longitude: float, latitude: float) -> Snap:
        point = shapely.Point(self.projection.project(longitude, latitude))
        piece = int(self.tree.nearest(point))
        line = self.lines[piece]
        share = line.project(point, normalized=True)
        found = line.interpolate(share, normalized=True)
        position = self.projection.to_degrees(np.array([found.x, found.y]))
        return Snap(
            piece=piece,
            offset_m=share * self.pieces[piece].length_m,
            longitude=float(position[0]),
            latitude=float(position[1]),
            distance_m=point.distance(line),
        )

    def estimate_bytes(self) -> int:
        """Approximate memory of the lists and shapes that make up the graph."""
        turns = sum(
            sys.getsizeof(row) + sum(sys.getsizeof(turn) + 24 for turn in row)
            for row in self.turns
        )
        points = int(shapely.get_num_coordinates(self.lines).sum())
        # A shape takes about 200 bytes and 16 more per point.
        shapes = 200 * len(self.lines) + 16 * points
        records = sum(
            sys.getsizeof(item) + sys.getsizeof(getattr(item, "__dict__", None))
            for items in (self.segments, self.nodes, self.pieces)
            for item in items
        )
        # Bearings are separate numbers, and each segment also keeps its own shape.
        lists = 2 * len(self.leaving) * (24 + 8) + 8 * len(self.allowed)
        return turns + 2 * shapes + records + lists


def cut(
    line: shapely.LineString, shares: list[float]
) -> list[tuple[float, float, shapely.LineString]]:
    """Divide a line at shares of its length."""
    if not shares:
        return [(0.0, 1.0, line)]
    limits = [0.0, *shares, 1.0]
    return [
        (start, end, shapely.ops.substring(line, start, end, normalized=True))
        for start, end in zip(limits, limits[1:], strict=False)
    ]


class GraphBuilder:
    def __init__(self, data: NetworkData, drive_on_left: bool) -> None:
        self.data = data
        self.drive_on_left = drive_on_left
        self.projection = Projection(data.longitude, data.latitude)
        self.nodes: list[Node] = []
        self.numbers: dict[int, int] = {}
        self.pieces: list[Piece] = []
        self.shapes: list[shapely.LineString] = []

    def get_node(self, junction: int, position: tuple[float, float]) -> int:
        if junction not in self.numbers:
            self.numbers[junction] = len(self.nodes)
            self.nodes.append(Node(*position, junction in self.data.boundary))
        return self.numbers[junction]

    def add_node(self, node: Node) -> int:
        self.nodes.append(node)
        return len(self.nodes) - 1

    def add_segment(
        self, index: int, line: shapely.LineString, points: list[PointData]
    ) -> None:
        """Add a segment, divided at the gates and signals within it."""
        segment = self.data.segments[index]
        placed = sorted(
            (
                (
                    line.project(
                        shapely.Point(self.projection.project(p.longitude, p.latitude)),
                        normalized=True,
                    ),
                    p,
                )
                for p in points
            ),
            key=lambda item: item[0],
        )
        node = self.get_node(segment.start, line.coords[0])
        last = self.get_node(segment.end, line.coords[-1])
        parts = cut(line, [share for share, _ in placed])
        for (start, end, shape), (_, point) in zip(
            parts, [*placed, (1.0, None)], strict=True
        ):
            following = last
            if point is not None:
                position = shape.coords[-1]
                following = self.add_node(
                    Node(
                        *position,
                        gate=point.access,
                        signal=point.kind == "traffic_signals",
                    )
                )
            self.pieces.append(
                Piece(
                    segment=index,
                    start=node,
                    end=following,
                    from_m=start * segment.length_m,
                    length_m=(end - start) * segment.length_m,
                )
            )
            self.shapes.append(shape)
            node = following
            if point is not None and point.access == "closed":
                # The road ends on both sides of a closed gate.
                node = self.add_node(Node(*shape.coords[-1]))
                self.nodes[following].gate = None

    def build(self) -> RoadGraph:
        data = self.data
        within: dict[int, list[PointData]] = defaultdict(list)
        for point in data.points:
            if point.segment_id is not None:
                within[point.segment_id].append(point)
        paths = np.array([segment.path for segment in data.segments])
        lines = shapely.transform(paths, self.projection.to_metres)
        for index, line in enumerate(lines):
            self.add_segment(index, line, within[data.segments[index].id])
        for point in data.points:
            if point.junction_id is not None and point.junction_id in self.numbers:
                node = self.nodes[self.numbers[point.junction_id]]
                node.gate = point.access or node.gate
                node.signal = node.signal or point.kind == "traffic_signals"

        shapes = np.array(self.shapes)
        leaving, arriving = measure_bearings(shapes)
        by_segment: dict[int, list[int]] = defaultdict(list)
        for number, piece in enumerate(self.pieces):
            by_segment[data.segments[piece.segment].id].append(number)
        graph = RoadGraph(
            projection=self.projection,
            segments=list(data.segments),
            nodes=self.nodes,
            pieces=self.pieces,
            lines=shapes,
            turns=[],
            allowed=[
                direction == 0 or not data.segments[piece.segment].oneway
                for piece in self.pieces
                for direction in (0, 1)
            ],
            leaving=leaving,
            arriving=arriving,
            straightness=self.measure_straightness(shapes),
            pieces_by_segment=dict(by_segment),
        )
        graph.turns = self.find_turns(graph)
        return graph

    def measure_straightness(self, shapes: np.ndarray) -> float:
        """Keeps estimates below the true length in spite of the simple projection."""
        true = np.array([piece.length_m for piece in self.pieces])
        drawn = shapely.length(shapes)
        ratios = true[drawn > 0] / drawn[drawn > 0]
        return float(min(1.0, ratios.min(initial=1.0))) * (1 - 1e-9)

    def find_turns(self, graph: RoadGraph) -> list[Sequence[Turn]]:
        starting: dict[int, list[int]] = defaultdict(list)
        ends: dict[int, int] = defaultdict(int)
        for arc, allowed in enumerate(graph.allowed):
            ends[graph.get_start(arc)] += 1
            if allowed:
                starting[graph.get_start(arc)].append(arc)
        rules: dict[int, list[RestrictionData]] = defaultdict(list)
        for rule in self.data.restrictions:
            if rule.junction_id in self.numbers:
                rules[self.numbers[rule.junction_id]].append(rule)

        turns: list[Sequence[Turn]] = []
        for arc, allowed in enumerate(graph.allowed):
            node = graph.get_end(arc)
            if not allowed:
                turns.append(())
                continue
            options = [
                following
                for following in starting[node]
                if following != arc ^ 1
                and self.nodes[node].gate != "closed"
                and is_permitted(graph, arc, following, rules[node])
            ]
            if not options and self.can_turn_round(arc, node, starting[node]):
                options = [arc ^ 1]
            turns.append(
                tuple(
                    (
                        following,
                        get_turn_seconds(
                            graph, arc, following, ends[node], self.drive_on_left
                        ),
                    )
                    for following in options
                )
            )
        return turns

    def can_turn_round(self, arc: int, node: int, starting: list[int]) -> bool:
        """Turning round is only possible where a two-way road has no way on."""
        if self.nodes[node].gate == "closed":
            return arc ^ 1 in starting
        return starting == [arc ^ 1] and not self.nodes[node].boundary


def is_permitted(
    graph: RoadGraph, arc: int, following: int, rules: Iterable[RestrictionData]
) -> bool:
    start, end = (graph.get_segment(a).osm_way_id for a in (arc, following))
    return not any(
        rule.from_way_id == start
        and (
            rule.to_way_id == end
            if rule.kind.startswith("no_")
            else rule.to_way_id != end
        )
        for rule in rules
    )


def measure_bearings(lines: np.ndarray) -> tuple[list[float], list[float]]:
    """Bearings of both arcs of every piece when leaving its start and reaching its end."""
    lengths = shapely.length(lines)
    reach = np.minimum(lengths, BEARING_LENGTH_M)

    def get_points(distances: np.ndarray) -> np.ndarray:
        return shapely.get_coordinates(shapely.line_interpolate_point(lines, distances))

    def get_bearings(start: np.ndarray, end: np.ndarray) -> np.ndarray:
        east, north = (end - start).T
        return np.degrees(np.arctan2(east, north)) % 360

    zero = np.zeros_like(lengths)
    first = get_bearings(get_points(zero), get_points(reach))
    last = get_bearings(get_points(lengths - reach), get_points(lengths))
    leaving = np.column_stack([first, (last + 180) % 360]).ravel()
    arriving = np.column_stack([last, (first + 180) % 360]).ravel()
    return leaving.tolist(), arriving.tolist()


def build_graph(data: NetworkData, drive_on_left: bool = True) -> RoadGraph:
    return GraphBuilder(data, drive_on_left).build()
