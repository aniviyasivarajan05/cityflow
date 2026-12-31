"""Causes of delay at the roadside: people crossing, buses at stops and vehicles at the kerb.

Bus stops and crossings come from OpenStreetMap. How often and how long they hold up traffic
is assumed. No vehicle is added for them, so the demand stays the same.
"""

import hashlib
import json
import logging
import math
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import quoteattr

import httpx2
import igraph
import numpy as np
import pandas as pd
import shapely

from data_pipeline.config import NetworkPaths, NetworkSettings
from data_pipeline.network.graph import get_degree_lengths
from data_pipeline.network.overpass import (
    ATTEMPTS,
    FIRST_WAIT_SECONDS,
    LONGEST_WAIT_SECONDS,
    MAIN_CLASSES,
    Extract,
    RetryableError,
    fetch,
    read_data_date,
)
from simulation.assumptions import END_HOUR, START_HOUR, Assumptions
from simulation.errors import SimulationError
from simulation.matching import Edge, Matcher
from simulation.network import StudyArea, StudySegment

logger = logging.getLogger(__name__)

USER_AGENT = "CityFlow roadside import/1.0 (one cached request per city)"
# Bus stops are mapped beside the road, crossings on it or as a path across it.
MOST_DISTANCE_M = {"bus_stop": 15.0, "crossing": 5.0}
# A stop is left out if a second road is almost as near.
CLEAR_DISTANCE_M = 2.0
# Traffic needs room to stop between a crossing and a junction.
JUNCTION_DISTANCE_M = 15.0
CROSSING_SPACING_M = 30.0
# Buses do not call at two stops that are this close, which are often one stop mapped twice.
STOP_SPACING_M = 150.0
SHORTEST_KERB_M = 30.0
KERB_MARGIN_M = 10.0
WALKING_SPEED = 1.2
YELLOW_SECONDS = 3
SHORTEST_GREEN_SECONDS = 10
DAY_SECONDS = 86400
PEOPLE_PROGRAM = "people"


@dataclass(frozen=True)
class Place:
    id: str
    kind: str  # bus_stop or crossing
    name: str | None
    location: tuple[float, float]


@dataclass(frozen=True)
class Crossing:
    segment: int
    position_m: float
    mapped: bool
    central: bool


@dataclass(frozen=True)
class Stop:
    """A vehicle that stands in the outermost lane for some time."""

    edge: str
    position_m: float
    seconds: float


# Download


def build_query(area: dict[str, float], timeout: int) -> str:
    around = f"around:{area['radius_m']},{area['latitude']},{area['longitude']}"
    return (
        f"[out:json][timeout:{timeout}];("
        f'nwr["highway"="bus_stop"]({around});'
        f'node["highway"="crossing"]({around});'
        f'way["footway"="crossing"]({around}););'
        "out center tags qt;"
    )


def download_places(
    settings: NetworkSettings,
    path: Path,
    details: Path,
    area: dict[str, float],
    client: httpx2.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Extract:
    """Return the saved extract, or request it once.

    The road extract holds roads only, and bus stops are mapped beside them.
    """
    query = build_query(area, settings.overpass_timeout_seconds)
    if path.exists() and details.exists():
        saved = Extract(**json.loads(details.read_text(encoding="utf-8")))
        if saved.query == query and saved.sha256 == hashlib.sha256(path.read_bytes()).hexdigest():
            return saved
    timeout = httpx2.Timeout(settings.overpass_timeout_seconds + 30, connect=15)
    with client or httpx2.Client(timeout=timeout) as session:
        session.headers["User-Agent"] = USER_AGENT
        for attempt in range(1, ATTEMPTS + 1):
            logger.info("Requesting bus stops and crossings, attempt %d", attempt)
            try:
                content = fetch(session, settings.overpass_url, query)
                data_date = read_data_date(content)
                break
            except RetryableError as exc:
                if attempt == ATTEMPTS:
                    raise SimulationError(f"Overpass failed: {exc}") from exc
                wait = exc.wait_seconds or FIRST_WAIT_SECONDS * 2 ** (attempt - 1)
                sleep(min(wait, LONGEST_WAIT_SECONDS))
    extract = Extract(
        query=query,
        url=settings.overpass_url,
        data_date=data_date,
        downloaded_at=datetime.now(UTC).isoformat(timespec="seconds"),
        sha256=hashlib.sha256(content).hexdigest(),
        bytes=len(content),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    # The checksum in the details makes an interrupted download invalid.
    details.write_text(json.dumps(asdict(extract), indent=2), encoding="utf-8")
    return extract


def read_places(path: Path) -> list[Place]:
    places = []
    for item in json.loads(path.read_text(encoding="utf-8"))["elements"]:
        tags, centre = item["tags"], item.get("center", item)
        places.append(
            Place(
                f"{item['type']}/{item['id']}",
                "bus_stop" if tags.get("highway") == "bus_stop" else "crossing",
                tags.get("name"),
                (centre["lon"], centre["lat"]),
            )
        )
    return sorted(places, key=lambda place: place.id)


def get_places_paths(paths: NetworkPaths) -> tuple[Path, Path]:
    return paths.raw / "roadside.json", paths.raw / "roadside-extract.json"


# Places on roads


class Roads:
    """Finds the main road to which a place belongs."""

    def __init__(self, study: StudyArea, assumptions: Assumptions) -> None:
        area = assumptions.study_area
        self.centre = np.array([area["longitude"], area["latitude"]])
        self.scale = np.array(get_degree_lengths(area["latitude"]))
        self.radius = assumptions["demand.centre_attraction"]["radius_m"]
        self.segments = {
            s.id: s
            for s in study.segments
            if s.road_class.removesuffix("_link") in MAIN_CLASSES
        }
        self.lines = {
            number: shapely.LineString(self.to_metres(segment.points))
            for number, segment in self.segments.items()
        }

    def to_metres(self, degrees: Iterable) -> np.ndarray:
        return (np.array(degrees, dtype=float) - self.centre) * self.scale

    def is_central(self, x: float, y: float) -> bool:
        return math.hypot(x, y) <= self.radius

    def find(self, place: Place) -> tuple[int, float] | None:
        """The segment and the position along it, or None if the road is not clear."""
        point = shapely.Point(self.to_metres([place.location])[0])
        near = sorted((line.distance(point), number) for number, line in self.lines.items())
        if not near or near[0][0] > MOST_DISTANCE_M[place.kind]:
            return None
        distance, number = near[0]
        if place.kind == "bus_stop" and any(
            other - distance < CLEAR_DISTANCE_M and not self.continues(number, second)
            for other, second in near[1:4]
        ):
            return None
        return number, self.lines[number].project(point)

    def continues(self, first: int, second: int) -> bool:
        a, b = self.segments[first], self.segments[second]
        return a.osm_way_id == b.osm_way_id or (a.name is not None and a.name == b.name)


def find_crossings(
    study: StudyArea, places: Iterable[Place], assumptions: Assumptions
) -> tuple[list[Crossing], dict[str, int]]:
    """Mapped crossings of main roads, and assumed ones on named central streets."""
    if not assumptions["roadside.crossing_groups_per_hour"]:
        return [], {}
    roads = Roads(study, assumptions)
    chosen: dict[int, list[Crossing]] = {}
    counts: Counter[str] = Counter()

    def add(number: int, position: float, mapped: bool) -> bool:
        line = roads.lines[number]
        if line.length < 2 * JUNCTION_DISTANCE_M + 5:
            return False
        position = float(
            np.clip(position, JUNCTION_DISTANCE_M, line.length - JUNCTION_DISTANCE_M)
        )
        others = chosen.setdefault(number, [])
        if any(abs(o.position_m - position) < CROSSING_SPACING_M for o in others):
            return False
        point = line.interpolate(position)
        others.append(Crossing(number, position, mapped, roads.is_central(point.x, point.y)))
        return True

    for place in places:
        if place.kind != "crossing":
            continue
        found = roads.find(place)
        if found is None:
            counts["mapped_not_on_a_main_road"] += 1
        elif add(*found, True):
            counts["mapped"] += 1
        else:
            counts["mapped_too_close_to_another_or_a_junction"] += 1
    spacing = assumptions["roadside.assumed_crossing_spacing_m"]
    names = set(assumptions["roadside.central_streets"])
    for number, segment in sorted(roads.segments.items()):
        line = roads.lines[number]
        middle = line.interpolate(0.5, normalized=True)
        if segment.name not in names or not roads.is_central(middle.x, middle.y):
            continue
        for index in range(round(line.length / spacing)):
            position = (index + 0.5) * line.length / round(line.length / spacing)
            if all(
                abs(o.position_m - position) >= spacing / 2 for o in chosen.get(number, [])
            ) and add(number, position, False):
                counts["assumed"] += 1
    crossings = [c for group in chosen.values() for c in group]
    return sorted(crossings, key=lambda c: (c.segment, c.position_m)), dict(counts)


def find_edge(
    matcher: Matcher, segment: int, point: np.ndarray, backward: bool | None
) -> tuple[Edge, float] | None:
    """The part of a segment next to a point, with the position along its lanes."""
    best = None
    for match in matcher.by_segment.get(segment, []):
        if backward is not None and match.backward != backward:
            continue
        edge = matcher.network.edges[match.edge]
        line = shapely.LineString(edge.lane_shape)
        distance = line.distance(shapely.Point(point))
        if best is None or distance < best[0]:
            share = line.project(shapely.Point(point), normalized=True)
            best = distance, edge, share * edge.length_m
    return best[1:] if best else None


def find_bus_stops(
    matcher: Matcher, places: Iterable[Place], assumptions: Assumptions
) -> tuple[dict[str, list[float]], dict[str, int]]:
    """Positions of the bus stops by edge. Buses stop at the kerb on the left."""
    roads = Roads(matcher.study, assumptions)
    stops: dict[str, list[float]] = {}
    counts: Counter[str] = Counter()
    for place in places:
        if place.kind != "bus_stop":
            continue
        found = roads.find(place)
        if found is None:
            counts["no_clear_road"] += 1
            continue
        number, position = found
        segment, line = roads.segments[number], roads.lines[number]
        backward = None if segment.oneway else is_on_the_right(roads, line, place, position)
        point = matcher.projection.to_metres(np.array([place.location]))[0]
        located = find_edge(matcher, number, point, backward)
        if located is None or located[0].length_m < SHORTEST_KERB_M / 2:
            counts["road_too_short"] += 1
            continue
        edge, along = located
        if "bus" not in edge.vehicle_classes:
            counts["closed_to_buses"] += 1
            continue
        along = float(np.clip(along, min(12, edge.length_m - 1), edge.length_m - 1))
        stops.setdefault(edge.id, []).append(round(along, 1))
        counts["used"] += 1
    return {edge: sorted(set(values)) for edge, values in stops.items()}, dict(counts)


def is_on_the_right(
    roads: Roads, line: shapely.LineString, place: Place, position: float
) -> bool:
    """Whether a stop lies right of the stored direction, so it serves the other one."""
    first = line.interpolate(max(position - 2, 0))
    last = line.interpolate(min(position + 2, line.length))
    x, y = roads.to_metres([place.location])[0]
    return (last.x - first.x) * (y - first.y) - (last.y - first.y) * (x - first.x) < 0


# Stops of vehicles


class PathFinder:
    """Fastest paths on empty roads, to find the bus stops that a bus passes."""

    def __init__(self, matcher: Matcher, vehicle_class: str) -> None:
        network = matcher.network
        self.names = [
            e.id for e in network.edges.values() if vehicle_class in e.vehicle_classes
        ]
        self.number = {name: index for index, name in enumerate(self.names)}
        links = [
            (self.number[start], self.number[end])
            for start in self.names
            for end in network.list_following(start, vehicle_class)
        ]
        self.graph = igraph.Graph(n=len(self.names), edges=links, directed=True)
        self.weights = [
            network.edges[self.names[end]].length_m / network.edges[self.names[end]].speed_kmh
            for _, end in links
        ]
        self.known: dict[str, dict[str, list[str]]] = {}

    def find(self, start: str, end: str, ends: Iterable[str]) -> list[str]:
        if start not in self.known:
            targets = sorted(set(ends))
            paths = self.graph.get_shortest_paths(
                self.number[start],
                [self.number[name] for name in targets],
                self.weights,
                output="vpath",
            )
            self.known[start] = {
                name: [self.names[index] for index in path]
                for name, path in zip(targets, paths, strict=True)
            }
        return self.known[start][end]


def list_kerbs(matcher: Matcher, assumptions: Assumptions) -> set[str]:
    """Edges of central main roads at which vehicles stop for passengers or to park."""
    roads = Roads(matcher.study, assumptions)
    kerbs = set()
    for number, line in roads.lines.items():
        middle = line.interpolate(0.5, normalized=True)
        if roads.is_central(middle.x, middle.y):
            kerbs |= {
                match.edge
                for match in matcher.by_segment.get(number, [])
                if matcher.network.edges[match.edge].length_m >= SHORTEST_KERB_M
            }
    return kerbs


def draw_dwell(
    rng: np.random.Generator, mean: float, shortest: float, longest: float
) -> float:
    """Times at a stop are uneven: most are short and a few are long."""
    spread = 0.5
    value = rng.lognormal(math.log(mean) - spread**2 / 2, spread)
    return round(float(np.clip(value, shortest, longest)), 1)


def add_stops(
    trips: pd.DataFrame,
    matcher: Matcher,
    bus_stops: dict[str, list[float]],
    assumptions: Assumptions,
    seed: int,
) -> pd.DataFrame:
    """Let buses call at stops, and others stand at the kerb where they start or end."""
    # A sequence of its own keeps the trips the same as without stops.
    rng = np.random.default_rng([seed, 1])
    kerb_seconds = assumptions["roadside.kerb_seconds"]
    dwell = assumptions["roadside.bus_dwell_seconds"]
    kerbs = list_kerbs(matcher, assumptions) if any(kerb_seconds.values()) else set()
    edges = matcher.network.edges
    finder = PathFinder(matcher, "bus") if dwell and bus_stops else None
    bus_ends = set(trips.loc[trips["vehicle"] == "bus", "destination"])
    first, last, calls = [], [], []

    def draw_kerb(edge: str, seconds: float) -> Stop | None:
        if edge not in kerbs or not seconds:
            return None
        length = edges[edge].length_m
        position = round(float(rng.uniform(KERB_MARGIN_M, length - KERB_MARGIN_M)), 1)
        return Stop(edge, position, draw_dwell(rng, seconds, 3, 4 * seconds))

    for row in trips.itertuples():
        starts_inside = row.kind in ("outbound", "internal")
        ends_inside = row.kind in ("inbound", "internal")
        seconds = kerb_seconds.get(row.vehicle, 0)
        first.append(draw_kerb(row.origin, seconds) if starts_inside else None)
        last.append(draw_kerb(row.destination, seconds) if ends_inside else None)
        served: list[Stop] = []
        if row.vehicle == "bus" and finder is not None:
            path = finder.find(row.origin, row.destination, bus_ends)
            served = list_calls(path, edges, bus_stops, dwell, rng)
        calls.append(served)
    return trips.assign(first_stop=first, last_stop=last, calls=calls)


def list_calls(
    path: list[str],
    edges: dict[str, Edge],
    bus_stops: dict[str, list[float]],
    dwell: float,
    rng: np.random.Generator,
) -> list[Stop]:
    calls, travelled, previous = [], 0.0, -math.inf
    for index, name in enumerate(path):
        for position in bus_stops.get(name, []):
            place = travelled + position
            # A bus that has just entered the area cannot stop at once.
            if place - previous < STOP_SPACING_M or (index == 0 and position < 40):
                continue
            # Buses do not all stop at the same metre.
            position = max(position - float(rng.uniform(0, 10)), min(position, 11.0))
            calls.append(Stop(name, round(position, 1), draw_dwell(rng, dwell, 8, 4 * dwell)))
            previous = place
        travelled += edges[name].length_m
    return calls


# People at crossings


def measure_crossing(segment: StudySegment, lane_width: float) -> float:
    """Seconds for which a group keeps the road."""
    return segment.lanes * lane_width / WALKING_SPEED + 3


def write_crossings(
    path: Path,
    signals: dict[str, tuple[int, float, bool]],
    assumptions: Assumptions,
    seed: int | None,
) -> int:
    """Write when people hold up traffic at each crossing during the whole day.

    `signals` holds the number of lanes across which traffic waits, the seconds for which a
    group keeps the road, and whether the crossing is central. Without a seed nobody crosses.
    Returns the number of groups between 06:00 and 22:00.
    """
    shares = np.array(assumptions["demand.hourly_shares"])
    activity = shares / shares.max()
    rate = assumptions["roadside.crossing_groups_per_hour"]
    outside = assumptions["roadside.crossing_share_outside_centre"]
    groups, lines = 0, ["<additional>"]
    for index, (name, (links, seconds, central)) in enumerate(sorted(signals.items())):
        phases, now = [], 0.0
        if seed is not None:
            rng = np.random.default_rng([seed, 2, index])
            now = assumptions.start_seconds - 1800
            phases.append((now, "G"))
            while now < END_HOUR * 3600:
                hour = int(np.clip(now // 3600 - START_HOUR, 0, len(activity) - 1))
                hourly = rate * activity[hour] * (1 if central else outside)
                gap = max(SHORTEST_GREEN_SECONDS, round(rng.exponential(3600 / hourly)))
                hold = max(4, round(seconds * rng.uniform(0.8, 1.2)))
                phases += [(gap, "G"), (YELLOW_SECONDS, "y"), (hold, "r")]
                groups += START_HOUR * 3600 <= now + gap < END_HOUR * 3600
                now += gap + YELLOW_SECONDS + hold
        phases.append((DAY_SECONDS - now, "G"))
        lines.append(
            f'<tlLogic id={quoteattr(name)} type="static" programID="{PEOPLE_PROGRAM}" '
            'offset="0">'
        )
        lines += [f'<phase duration="{d:g}" state="{s * links}"/>' for d, s in phases]
        lines.append("</tlLogic>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([*lines, "</additional>"]), encoding="utf-8")
    return int(groups)
