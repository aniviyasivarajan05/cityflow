"""Builds the SUMO network of the study area from the stored road network.

The stored segments come from the saved OpenStreetMap extract. Each one is written as a road
of its own under its stored number, so SUMO cuts the roads at the same places and its edges
keep the number of the segment they belong to.
"""

import json
import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np
import pyarrow.parquet as pq
import shapely

from data_pipeline.config import NetworkPaths
from data_pipeline.network.attributes import ASSUMED_SPEED_KMH
from data_pipeline.network.graph import Area, get_degree_lengths
from data_pipeline.network.overpass import load_extract
from simulation.assumptions import Assumptions
from simulation.errors import SimulationError
from simulation.sumo import run_program

# Main roads have priority over minor ones at junctions without signals.
CLASS_PRIORITY = {
    "motorway": 14,
    "trunk": 13,
    "primary": 12,
    "secondary": 11,
    "tertiary": 10,
    "motorway_link": 9,
    "trunk_link": 8,
    "primary_link": 7,
    "secondary_link": 6,
    "tertiary_link": 5,
    "unclassified": 4,
    "residential": 3,
    "road": 3,
    "living_street": 2,
    "service": 1,
}
# Lane markings that netconvert can use where they are mapped
LANE_TAGS = ("turn:lanes", "turn:lanes:forward", "turn:lanes:backward")
# Added to the class of roads with narrower lanes, which become a type of their own
NARROW = "_narrow"
# Distance from a closed gate at which the roads on both sides end
GATE_GAP_M = 1
NETCONVERT_OPTIONS = (
    "--lefthand",
    "--output.original-names",
    # Dual carriageways cross at several points, which act as one junction.
    "--junctions.join",
    "--tls.guess-signals",
    "--tls.discard-simple",
    "--tls.join",
    "--tls.default-type=actuated",
    "--osm.turn-lanes",
    # Like the route planner, vehicles turn round at dead ends only.
    "--no-turnarounds.except-deadend",
)


@dataclass(frozen=True)
class StudySegment:
    id: int
    osm_way_id: int
    start: int
    end: int
    name: str | None
    road_class: str
    oneway: bool
    roundabout: bool
    lanes: int
    lanes_assumed: bool
    speed_kmh: float
    level: int
    length_m: float
    points: tuple[tuple[float, float], ...]  # Longitude and latitude
    speed_assumed: bool = False
    # Only for roads that are narrower than the others
    lane_width_m: float | None = None


@dataclass(frozen=True)
class RoadPoint:
    kind: str  # gate or traffic_signals
    access: str | None
    junction_id: int | None
    segment_id: int | None
    location: tuple[float, float]


@dataclass(frozen=True)
class Restriction:
    id: int
    kind: str
    junction_id: int
    from_way_id: int
    to_way_id: int


@dataclass
class StudyArea:
    segments: list[StudySegment]
    points: list[RoadPoint] = field(default_factory=list)
    restrictions: list[Restriction] = field(default_factory=list)
    # Junctions where stored roads continue outside the study area
    gateways: frozenset[int] = frozenset()
    # Mapped lane markings by OpenStreetMap way
    lane_tags: dict[int, dict[str, str]] = field(default_factory=dict)
    left_out: dict[str, int] = field(default_factory=dict)

    @property
    def length_m(self) -> float:
        return sum(segment.length_m for segment in self.segments)


def read_study_area(paths: NetworkPaths, assumptions: Assumptions) -> StudyArea:
    """Select the stored roads with any part inside the radius."""
    extract, elements = load_extract(paths)
    try:
        results = json.loads(paths.results.read_text(encoding="utf-8"))
        rows = pq.read_table(paths.segments).to_pylist()
        points = pq.read_table(paths.road_points).to_pylist()
        restrictions = pq.read_table(paths.turn_restrictions).to_pylist()
    except OSError as exc:
        raise SimulationError(
            "There is no road network. Run `python -m data_pipeline network` first"
        ) from exc
    if results["extract"]["sha256"] != extract.sha256:
        raise SimulationError("The road network was built from another extract. Build it again")

    segments = [
        StudySegment(
            id=row["id"],
            osm_way_id=row["osm_way_id"],
            start=row["start_id"],
            end=row["end_id"],
            points=tuple(map(tuple, shapely.get_coordinates(shapely.from_wkb(row["path"])))),
            **{
                name: row[name]
                for name in (
                    "name",
                    "road_class",
                    "oneway",
                    "roundabout",
                    "lanes",
                    "lanes_assumed",
                    "speed_kmh",
                    "speed_assumed",
                    "level",
                    "length_m",
                )
            },
        )
        for row in rows
        # Roads outside the routing network cannot be reached or left.
        if row["routable"]
    ]
    centre = assumptions.study_area
    area = Area(centre["longitude"], centre["latitude"], centre["radius_m"])
    study = select_area(segments, area)
    study.points = [
        RoadPoint(
            row["kind"],
            row["access"],
            row["junction_id"],
            row["segment_id"],
            shapely.get_coordinates(shapely.from_wkb(row["location"]))[0].tolist(),
        )
        for row in points
    ]
    study.restrictions = [
        Restriction(
            row["id"], row["kind"], row["junction_id"], row["from_way_id"], row["to_way_id"]
        )
        for row in restrictions
        if row["problem"] is None
    ]
    ways = {segment.osm_way_id for segment in study.segments}
    study.lane_tags = {
        item["id"]: tags
        for item in elements
        if item["type"] == "way"
        and item["id"] in ways
        and (tags := {k: item["tags"][k] for k in LANE_TAGS if k in item["tags"]})
    }
    return study


def select_area(segments: list[StudySegment], area: Area) -> StudyArea:
    """Keep the connected roads that touch the area and note where others were cut off."""
    inside = [segment for segment in segments if area.contains(list(segment.points))]
    if not inside:
        raise SimulationError("There are no roads in the study area")
    kept = find_main_part(inside)
    chosen = [segment for segment in inside if segment.id in kept]
    numbers = {segment.id for segment in chosen}
    inner = {node for segment in chosen for node in (segment.start, segment.end)}
    gateways = {
        node
        for segment in segments
        if segment.id not in numbers
        for node in (segment.start, segment.end)
        if node in inner
    }
    left_out = {"not connected inside the area": len(inside) - len(chosen)}
    return StudyArea(chosen, gateways=frozenset(gateways), left_out=left_out)


def find_main_part(segments: list[StudySegment]) -> set[int]:
    """Numbers of the segments in the longest connected part, whatever their direction."""
    parent: dict[int, int] = {}

    def find(node: int) -> int:
        while parent.setdefault(node, node) != node:
            parent[node] = node = parent[parent[node]]
        return node

    for segment in segments:
        parent[find(segment.start)] = find(segment.end)
    lengths: dict[int, float] = defaultdict(float)
    for segment in segments:
        lengths[find(segment.start)] += segment.length_m
    main = max(lengths, key=lambda part: (lengths[part], -part))
    return {segment.id for segment in segments if find(segment.start) == main}


class OsmWriter:
    """Writes the study area as an OpenStreetMap file.

    `crossings` holds the positions in metres at which people cross a segment. On the streets
    in `parking_streets`, parked vehicles take one lane.
    """

    def __init__(
        self,
        study: StudyArea,
        crossings: Mapping[int, Iterable[float]] | None = None,
        parking_streets: Iterable[str] = (),
        speed_factors: Mapping[str, float] | None = None,
    ) -> None:
        self.study = study
        self.crossings = crossings or {}
        self.parking_streets = set(parking_streets)
        self.speed_factors = speed_factors or {}
        # Point at each crossing, by segment and position
        self.crossing_nodes: dict[tuple[int, float], int] = {}
        self.nodes: dict[int, tuple[tuple[float, float], bool]] = {}
        self.ways: list[str] = []
        # Junction numbers are positive, so negative ones are free.
        self.next_node = -1
        # Dead ends at closed gates, which must not be joined again
        self.gate_ends: list[int] = []
        self.signals = {
            p.junction_id for p in study.points if p.kind == "traffic_signals" and p.junction_id
        }
        self.closed = {p.junction_id for p in study.points if p.access == "closed"} - {None}
        self.within: dict[int, list[RoadPoint]] = defaultdict(list)
        for point in study.points:
            if point.segment_id is not None:
                self.within[point.segment_id].append(point)

    def add_node(self, location: tuple[float, float], signal: bool = False) -> int:
        number = self.next_node
        self.next_node -= 1
        self.nodes[number] = (location, signal)
        return number

    def add_gate_end(
        self, location: tuple[float, float], before: tuple[float, float]
    ) -> int:
        """End a road just before a closed gate, without a connection to the others.

        netconvert joins points at the same place, so the ends are set apart.
        """
        east, north = get_degree_lengths(location[1])
        x, y = before[0] - location[0], before[1] - location[1]
        share = min(GATE_GAP_M / math.hypot(x * east, y * north), 0.5)
        end = (location[0] + share * x, location[1] + share * y)
        self.gate_ends.append(self.add_node(end))
        return self.gate_ends[-1]

    def add_end(
        self, junction: int, location: tuple[float, float], before: tuple[float, float]
    ) -> int:
        if junction in self.closed:
            return self.add_gate_end(location, before)
        self.nodes[junction] = (location, junction in self.signals)
        return junction

    def add_segment(self, segment: StudySegment) -> None:
        points = {tuple(point.location): point for point in self.within[segment.id]}
        places, crossings = insert_points(segment.points, self.crossings.get(segment.id, ()))
        last = len(places) - 1
        parts: list[list[int]] = [[]]
        for index, location in enumerate(places):
            if index in (0, last):
                junction = segment.start if index == 0 else segment.end
                before = places[1 if index == 0 else last - 1]
                parts[-1].append(self.add_end(junction, location, before))
                continue
            point = points.get(location)
            if point is not None and point.access == "closed":
                before, after = places[index - 1], places[index + 1]
                parts[-1].append(self.add_gate_end(location, before))
                parts.append([self.add_gate_end(location, after)])
                continue
            signal = point is not None and point.kind == "traffic_signals"
            parts[-1].append(self.add_node(location, signal or index in crossings))
            if index in crossings:
                self.crossing_nodes[segment.id, crossings[index]] = parts[-1][-1]
        for number, part in enumerate(parts):
            self.add_way(segment, part, number)

    def add_way(self, segment: StudySegment, nodes: list[int], part: int) -> None:
        tags = {
            "highway": segment.road_class + (NARROW if segment.lane_width_m else ""),
            "oneway": "yes" if segment.oneway else "no",
            "lanes": str(self.count_lanes(segment)),
            "maxspeed": f"{segment.speed_kmh * self.get_factor(segment):g}",
            "layer": str(segment.level),
        }
        if segment.name:
            tags["name"] = segment.name
        if segment.roundabout:
            tags["junction"] = "roundabout"
        tags |= self.study.lane_tags.get(segment.osm_way_id, {})
        lines = [f'<way id="{encode_way(segment.id, part)}">']
        lines += [f'<nd ref="{node}"/>' for node in nodes]
        lines += [f"<tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in tags.items()]
        self.ways.append("".join([*lines, "</way>"]))

    def count_lanes(self, segment: StudySegment) -> int:
        parked = segment.name in self.parking_streets and segment.oneway
        return max(1, segment.lanes - parked)

    def get_factor(self, segment: StudySegment) -> float:
        return self.speed_factors.get(segment.name, 1.0) if segment.name else 1.0

    def write(self, path: Path) -> None:
        for segment in self.study.segments:
            self.add_segment(segment)
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<osm version="0.6">']
        for number, ((longitude, latitude), signal) in self.nodes.items():
            tag = '<tag k="highway" v="traffic_signals"/>' if signal else ""
            lines.append(f'<node id="{number}" lat="{latitude}" lon="{longitude}">{tag}</node>')
        lines += self.ways
        lines += self.describe_restrictions()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join([*lines, "</osm>"]), encoding="utf-8")

    def describe_restrictions(self) -> Iterable[str]:
        for rule in self.study.restrictions:
            members = find_restricted_segments(self.study, rule)
            if members is None:
                continue
            start, end = members
            yield (
                f'<relation id="{rule.id}">'
                f'<member type="way" ref="{encode_way(start)}" role="from"/>'
                f'<member type="node" ref="{rule.junction_id}" role="via"/>'
                f'<member type="way" ref="{encode_way(end)}" role="to"/>'
                f'<tag k="type" v="restriction"/><tag k="restriction" v="{rule.kind}"/>'
                "</relation>"
            )


def insert_points(
    points: tuple[tuple[float, float], ...], positions: Iterable[float]
) -> tuple[list[tuple[float, float]], dict[int, float]]:
    """Add points at distances in metres along a line. Returns their places in the list."""
    east, north = get_degree_lengths(points[0][1])
    result, added = [points[0]], {}
    waiting = sorted(positions)
    travelled = 0.0
    for start, end in zip(points, points[1:], strict=False):
        length = math.hypot((end[0] - start[0]) * east, (end[1] - start[1]) * north)
        while waiting and waiting[0] < travelled + length:
            position = waiting.pop(0)
            share = (position - travelled) / length
            added[len(result)] = position
            result.append(tuple(a + share * (b - a) for a, b in zip(start, end, strict=True)))
        travelled += length
        result.append(end)
    return result, added


def encode_way(segment: int, part: int = 0) -> int:
    """Closed gates divide a segment, so its number is followed by that of the part."""
    if not 0 <= part < 10:
        raise SimulationError(f"Segment {segment} has too many gates")
    return segment * 10 + part


def find_restricted_segments(study: StudyArea, rule: Restriction) -> tuple[int, int] | None:
    """The two roads of a turn restriction, or None if they are not in the study area."""
    meeting = {
        segment.osm_way_id: segment.id
        for segment in study.segments
        if rule.junction_id in (segment.start, segment.end)
    }
    if rule.from_way_id in meeting and rule.to_way_id in meeting:
        return meeting[rule.from_way_id], meeting[rule.to_way_id]
    return None


def write_types(
    path: Path,
    heavy_classes: Iterable[str],
    lane_width: float,
    narrow_width: float | None = None,
) -> None:
    """Road types without the assumptions of SUMO, which are made for Europe."""
    widths = {"": lane_width} | ({NARROW: narrow_width} if narrow_width else {})
    heavy = set(heavy_classes)
    lines = ["<types>"]
    for name, priority in CLASS_PRIORITY.items():
        allowed = "passenger taxi motorcycle delivery"
        if name in heavy:
            allowed += " bus truck"
        lines += [
            f'<type id="highway.{name}{ending}" priority="{priority}" numLanes="1" '
            f'speed="{ASSUMED_SPEED_KMH[name] / 3.6:.2f}" width="{width}" '
            f'allow="{allowed}" oneway="false"/>'
            for ending, width in widths.items()
        ]
    path.write_text("\n".join([*lines, "</types>"]), encoding="utf-8")


def convert(
    osm: Path,
    types: Path,
    net: Path,
    gate_ends: Iterable[int] = (),
    crossings: Iterable[int] = (),
    open_lanes_m: float = 0,
) -> float:
    """Build the SUMO network.

    Gate ends and crossings are close to other points but stay separate. On roads shorter
    than `open_lanes_m`, every lane leads to every exit.
    """
    crossings = [str(number) for number in crossings]
    separate = [*map(str, gate_ends), *crossings]
    options = [*NETCONVERT_OPTIONS]
    if separate:
        options.append(f"--junctions.join-exclude={','.join(separate)}")
    if crossings:
        options.append(f"--tls.set={','.join(crossings)}")
        options.append(f"--tls.join-exclude={','.join(crossings)}")
    files = ["--osm-files", osm, "--type-files", types, "-o", net]
    seconds = run_program(
        "netconvert", [*files, *options], net.with_name("netconvert.log"), timeout=300
    )
    connections = list_missing_connections(net, open_lanes_m)
    if connections:
        additions = net.with_name("lanes.con.xml")
        additions.write_text(
            "\n".join(["<connections>", *connections, "</connections>"]), encoding="utf-8"
        )
        complete = net.with_name("complete.net.xml")
        seconds += run_program(
            "netconvert",
            ["-s", net, "-x", additions, "--output.original-names", "-o", complete],
            net.with_name("netconvert-lanes.log"),
            timeout=300,
        )
        complete.replace(net)
    return seconds


def count_links(net: Path) -> dict[str, int]:
    """Number of turns that each signal controls."""
    return {
        item.attrib["id"]: len(item.find("phase").attrib["state"])
        for item in ET.parse(net).getroot().iter("tlLogic")
    }


def list_missing_connections(net: Path, longest_m: float) -> list[str]:
    """Lanes of short roads that do not lead to an exit which the next lane can take.

    Vehicles cannot change lanes within a few metres, so they would get stuck there.
    """
    root = ET.parse(net).getroot()
    lanes, lengths = {}, {}
    for edge in root.iter("edge"):
        if "function" not in edge.attrib:
            lanes[edge.attrib["id"]] = len(edge.findall("lane"))
            lengths[edge.attrib["id"]] = float(edge.find("lane").attrib["length"])
    turns: dict[tuple[str, str], dict[int, ET.Element]] = defaultdict(dict)
    for item in root.iter("connection"):
        if item.attrib["from"] in lanes:
            turn = item.attrib["from"], item.attrib["to"]
            turns[turn].setdefault(int(item.attrib["fromLane"]), item)
    missing = []
    for (start, end), known in turns.items():
        if lengths[start] >= longest_m:
            continue
        # Large vehicles stay out of tight turns on every lane.
        limits = "".join(
            f" {name}={quoteattr(item.attrib[name])}"
            for item in [known[min(known)]]
            for name in ("allow", "disallow")
            if item.attrib.get(name)
        )
        wider = max(lanes[end] - lanes[start], 0)
        for lane in range(lanes[start]):
            if lane not in known:
                target = min(lane + wider, lanes[end] - 1)
                missing.append(
                    f'<connection from="{start}" to="{end}" fromLane="{lane}" '
                    f'toLane="{target}"{limits}/>'
                )
    return missing


def measure_turn(points: np.ndarray) -> float:
    """Signed area of a closed line. It is negative if the line runs clockwise."""
    x, y = points.T
    return float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum() / 2)
