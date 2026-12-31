"""Plans routes. Reads the network once and keeps it in memory."""

import asyncio
import logging
import math
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import asyncpg
import numpy as np
import shapely
import shapely.ops

from app.core.config import Settings
from app.routing import delays, emissions
from app.routing.alternatives import OVERLAP_LIMIT, find_alternatives, get_overlap
from app.routing.directions import Step, describe_route, get_name
from app.routing.graph import (
    NetworkData,
    PointData,
    RestrictionData,
    RoadGraph,
    SegmentData,
    Snap,
    build_graph,
)
from app.routing.search import Leg, Path, SearchTimeoutError, close, search
from app.routing.weights import (
    Objective,
    Weights,
    build_weights,
    get_stored_speeds,
)
from app.schemas.network import Coordinates, LineString
from app.schemas.routes import (
    Allowances,
    GateCounts,
    GraphSize,
    Route,
    RoutePlan,
    RoutePoint,
    RouteStep,
    RoutingInfo,
    Vehicle,
)
from app.services.errors import ServiceUnavailableError
from app.services.network import open_network

logger = logging.getLogger(__name__)

# How often a new network in the database is looked for
VERSION_CHECK_SECONDS = 60
SEARCHES_AT_ONCE = 2
OBJECTIVES: tuple[Objective, ...] = ("fastest", "shortest", "lowest_emissions")
# A search without a result examines all roads that the start leads to. That is most of
# the network, unless the start itself is cut off.
STUCK_SHARE = 0.5

SEGMENTS_QUERY = """
SELECT id, osm_way_id, start_id, end_id, name, ref, road_class, oneway, roundabout,
    speed_kmh, speed_assumed, length_m, ST_AsBinary(path) AS path
FROM network.segments WHERE network_id = $1 ORDER BY id
"""
BOUNDARY_QUERY = """
SELECT id FROM network.junctions WHERE network_id = $1 AND kind = 'boundary'
"""
POINTS_QUERY = """
SELECT kind, access, junction_id, segment_id,
    ST_X(location) AS longitude, ST_Y(location) AS latitude
FROM network.road_points WHERE network_id = $1 ORDER BY id
"""
RESTRICTIONS_QUERY = """
SELECT kind, junction_id, from_way_id, to_way_id
FROM network.turn_restrictions WHERE network_id = $1 AND problem IS NULL ORDER BY id
"""


class RouteRequestError(Exception):
    """The request cannot be used as it is. The message is returned to clients."""


class NoRouteError(Exception):
    """There is no legal route. The message is returned to clients."""


@dataclass(frozen=True)
class Place:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RouteRequest:
    start: Place
    destination: Place
    objective: Objective = "fastest"
    alternatives: int = 2
    closed: tuple[int, ...] = ()
    estimate: bool = True


@dataclass(frozen=True)
class LoadedNetwork:
    network_id: int
    loaded_at: datetime
    version: str
    city: str
    radius_km: float
    data_date: datetime
    data: NetworkData
    graph: RoadGraph
    speeds: list[float]
    weights: dict[Objective, Weights]
    megabytes: float


class RoutePlanner:
    def __init__(self, settings: Settings, pool: asyncpg.Pool) -> None:
        self.settings = settings
        self.pool = pool
        self.loaded: LoadedNetwork | None = None
        self.checked_at = -math.inf
        self.loading = asyncio.Lock()
        self.searches = asyncio.Semaphore(SEARCHES_AT_ONCE)

    async def get_network(self) -> LoadedNetwork:
        """Return the network in memory. Load it if there is none or a new one."""
        async with self.loading:
            if self.loaded and time.monotonic() < self.checked_at + VERSION_CHECK_SECONDS:
                return self.loaded
            try:
                await self.refresh()
            except ServiceUnavailableError:
                if self.loaded is None:
                    raise
                logger.warning("Routing continues with the network in memory")
            self.checked_at = time.monotonic()
            assert self.loaded is not None
            return self.loaded

    async def refresh(self) -> None:
        async with open_network(self.pool, self.settings.city_name) as (
            connection,
            network,
        ):
            row = network.row
            if self.loaded and self.loaded.loaded_at == row["loaded_at"]:
                return
            # One snapshot, in case a new network is stored at the same moment
            async with connection.transaction(isolation="repeatable_read"):
                try:
                    tables = [
                        await connection.fetch(query, network.id)
                        for query in (
                            SEGMENTS_QUERY,
                            BOUNDARY_QUERY,
                            POINTS_QUERY,
                            RESTRICTIONS_QUERY,
                        )
                    ]
                except asyncpg.UndefinedTableError as exc:
                    raise ServiceUnavailableError(
                        "The road network has no driving rules yet. Load it again"
                    ) from exc
        started = time.monotonic()
        self.loaded = await asyncio.to_thread(
            prepare, row, tables, self.settings.network_drive_on_left
        )
        logger.info(
            "Road graph with %d arcs and %d turns built in %.1f s",
            self.loaded.graph.arc_count,
            self.loaded.graph.turn_count,
            time.monotonic() - started,
        )

    async def plan(self, request: RouteRequest) -> RoutePlan:
        network = await self.get_network()
        deadline = time.monotonic() + self.settings.routing_timeout_seconds
        try:
            async with asyncio.timeout(self.settings.routing_timeout_seconds):
                await self.searches.acquire()
        except TimeoutError as exc:
            raise ServiceUnavailableError(
                "Too many routes are being planned. Try again"
            ) from exc
        try:
            return await asyncio.to_thread(
                Planning(network, request, self.settings, deadline).run
            )
        except SearchTimeoutError as exc:
            raise ServiceUnavailableError("Planning the route took too long") from exc
        finally:
            self.searches.release()

    async def describe(self) -> RoutingInfo:
        network = await self.get_network()
        graph, data = network.graph, network.data
        gates = [point for point in data.points if point.kind == "gate"]
        access = Counter(gate.access for gate in gates)
        return RoutingInfo(
            city=network.city,
            centre=Coordinates(latitude=data.latitude, longitude=data.longitude),
            radius_km=network.radius_km,
            data_date=network.data_date,
            version=network.version,
            graph=GraphSize(
                nodes=len(graph.nodes),
                arcs=graph.arc_count,
                turns=graph.turn_count,
                megabytes=network.megabytes,
            ),
            gates=GateCounts(
                open=access["open"], closed=access["closed"], unclear=access["unclear"]
            ),
            unclear_gates=[
                Coordinates(latitude=gate.latitude, longitude=gate.longitude)
                for gate in gates
                if gate.access == "unclear"
            ],
            turn_restrictions=len(data.restrictions),
            traffic_signals=len(data.points) - len(gates),
            snap_limit_m=self.settings.routing_snap_limit_m,
            overlap_limit=OVERLAP_LIMIT,
            vehicle=Vehicle(
                name=emissions.VEHICLE,
                source=emissions.SOURCE,
                source_url=emissions.SOURCE_URL,
                source_licence=emissions.SOURCE_LICENCE,
            ),
            allowances=Allowances(
                turn=delays.TURN_SECONDS,
                crossing=delays.CROSSING_SECONDS,
                u_turn=delays.U_TURN_SECONDS,
                signal=delays.SIGNAL_SECONDS,
                unclear_gate=delays.GATE_SECONDS,
            ),
        )


def prepare(
    row: asyncpg.Record, tables: Sequence[list[asyncpg.Record]], drive_on_left: bool
) -> LoadedNetwork:
    roads, boundary, points, restrictions = tables
    paths = shapely.from_wkb([road["path"] for road in roads])
    data = NetworkData(
        longitude=row["longitude"],
        latitude=row["latitude"],
        segments=[
            SegmentData(
                id=road["id"],
                osm_way_id=road["osm_way_id"],
                start=road["start_id"],
                end=road["end_id"],
                name=road["name"],
                ref=road["ref"],
                road_class=road["road_class"],
                oneway=road["oneway"],
                roundabout=road["roundabout"],
                speed_kmh=round(road["speed_kmh"], 1),
                speed_assumed=road["speed_assumed"],
                length_m=road["length_m"],
                path=path,
            )
            for road, path in zip(roads, paths, strict=True)
        ],
        boundary=frozenset(junction["id"] for junction in boundary),
        points=[PointData(**point) for point in points],
        restrictions=[RestrictionData(**rule) for rule in restrictions],
    )
    graph = build_graph(data, drive_on_left)
    # Built now, so that the first request does not wait for it
    graph.tree  # noqa: B018
    speeds = get_stored_speeds(graph)
    return LoadedNetwork(
        network_id=row["id"],
        loaded_at=row["loaded_at"],
        version=f"{row['sha256'][:12]}-{row['loaded_seconds']}",
        city=row["city"],
        radius_km=row["radius_km"],
        data_date=row["data_date"],
        data=data,
        graph=graph,
        speeds=speeds,
        weights={name: build_weights(graph, speeds, name) for name in OBJECTIVES},
        megabytes=round(graph.estimate_bytes() / 1e6, 1),
    )


class Planning:
    """One request. It runs in a thread, because it only computes."""

    def __init__(
        self,
        network: LoadedNetwork,
        request: RouteRequest,
        settings: Settings,
        deadline: float,
    ) -> None:
        self.network = network
        self.graph = network.graph
        self.request = request
        self.snap_limit_m = settings.routing_snap_limit_m
        self.deadline = deadline

    def run(self) -> RoutePlan:
        request, graph = self.request, self.graph
        for segment in request.closed:
            if segment not in graph.pieces_by_segment:
                raise RouteRequestError(f"There is no road segment {segment} to close")
        start = self.snap(request.start, "start")
        destination = self.snap(request.destination, "destination")
        usual = self.network.weights[request.objective]
        weights = close(usual, graph, request.closed)

        result = self.search(weights, start, destination)
        original = None
        if request.closed:
            original = self.search(usual, start, destination).path
        if result.path is None:
            raise NoRouteError(self.explain(original is not None, result.explored))
        others = find_alternatives(
            graph,
            weights,
            start,
            destination,
            result.path,
            request.alternatives,
            self.deadline,
        )
        return RoutePlan(
            objective=request.objective,
            algorithm="a_star" if request.estimate else "dijkstra",
            explored=result.explored,
            start=self.build_point(request.start, start),
            destination=self.build_point(request.destination, destination),
            closed_segments=list(request.closed),
            routes=[
                self.build_route(path, result.path) for path in (result.path, *others)
            ],
            original=self.build_route(original, result.path) if original else None,
        )

    def search(self, weights: Weights, start: Snap, destination: Snap):
        return search(
            self.graph,
            weights,
            start,
            destination,
            estimate=self.request.estimate,
            deadline=self.deadline,
        )

    def snap(self, place: Place, name: str) -> Snap:
        distance = math.hypot(
            *self.graph.projection.project(place.longitude, place.latitude)
        )
        radius = self.network.radius_km
        if distance > radius * 1000:
            raise RouteRequestError(
                f"The {name} is outside the road network, which reaches {radius:g} km "
                f"from the centre of {self.network.city}"
            )
        snap = self.graph.snap(place.longitude, place.latitude)
        if snap.distance_m > self.snap_limit_m:
            raise RouteRequestError(
                f"The {name} is {snap.distance_m:.0f} m from the nearest road. Choose a "
                f"place within {self.snap_limit_m:.0f} m of a road"
            )
        if self.graph.get_segment(2 * snap.piece).id in self.request.closed:
            raise RouteRequestError(
                f"The {name} is on a closed road. Open the road or move the {name}"
            )
        return snap

    def explain(self, reachable_when_open: bool, explored: int) -> str:
        if reachable_when_open:
            return "The closed roads leave no route to the destination"
        if explored < STUCK_SHARE * self.graph.arc_count:
            return (
                "No route leads away from the start. The road may be behind a closed "
                "gate, one-way without a way on, or not connected with the network"
            )
        return (
            "The destination cannot be reached. The road may be behind a closed gate, "
            "one-way in the other direction, or not connected with the network"
        )

    def build_point(self, place: Place, snap: Snap) -> RoutePoint:
        segment = self.graph.get_segment(2 * snap.piece)
        return RoutePoint(
            latitude=place.latitude,
            longitude=place.longitude,
            road_latitude=round(snap.latitude, 6),
            road_longitude=round(snap.longitude, 6),
            distance_m=round(snap.distance_m, 1),
            segment_id=segment.id,
            road=get_name(segment),
        )

    def get_seconds(self, leg: Leg) -> float:
        return leg.delay_seconds + leg.length_m * 3.6 / self.network.speeds[leg.arc]

    def get_grams(self, leg: Leg) -> float:
        rate = emissions.get_grams_per_metre(self.network.speeds[leg.arc])
        idle = leg.delay_seconds * emissions.IDLE_GRAMS_PER_SECOND
        return idle + leg.length_m * rate

    def build_route(self, path: Path, best: Path) -> Route:
        graph, legs = self.graph, path.legs
        distance = math.fsum(leg.length_m for leg in legs)
        assumed = math.fsum(
            leg.length_m for leg in legs if graph.get_segment(leg.arc).speed_assumed
        )
        names: dict[str, float] = defaultdict(float)
        for leg in legs:
            segment = graph.get_segment(leg.arc)
            if name := get_name(segment):
                names[name] += leg.length_m
        gates = [
            graph.nodes[graph.get_start(leg.arc)]
            for leg in legs[1:]
            if graph.nodes[graph.get_start(leg.arc)].gate == "unclear"
        ]
        return Route(
            distance_m=round(distance, 1),
            duration_s=round(math.fsum(map(self.get_seconds, legs)), 1),
            junction_delay_s=round(math.fsum(leg.delay_seconds for leg in legs), 1),
            co2_g=round(math.fsum(map(self.get_grams, legs)), 1),
            assumed_speed_share=round(assumed / distance, 4) if distance else 0,
            overlap=round(get_overlap(graph, path, best), 4),
            road_names=sorted(names, key=lambda name: -names[name]),
            unclear_gates=[self.build_position(gate.x, gate.y) for gate in gates],
            segment_ids=list(
                dict.fromkeys(graph.get_segment(leg.arc).id for leg in legs)
            ),
            steps=[self.build_step(step, legs[-1]) for step in describe_route(graph, path)],
            geometry=LineString(type="LineString", coordinates=self.draw(legs)),
        )

    def build_position(self, x: float, y: float) -> Coordinates:
        longitude, latitude = self.graph.projection.to_degrees(np.array([x, y]))
        return Coordinates(
            latitude=round(float(latitude), 6), longitude=round(float(longitude), 6)
        )

    def build_step(self, step: Step, last: Leg) -> RouteStep:
        lengths: dict[int, float] = defaultdict(float)
        for leg in step.legs:
            lengths[self.graph.get_segment(leg.arc).id] += leg.length_m
        if step.legs:
            place = self.cut(step.legs[0])[0]
        else:
            place = self.cut(last)[-1]
        return RouteStep(
            kind=step.kind,
            instruction=step.instruction,
            road=step.road,
            distance_m=round(math.fsum(leg.length_m for leg in step.legs), 1),
            duration_s=round(math.fsum(map(self.get_seconds, step.legs)), 1),
            position=self.build_position(*place),
            segment_id=max(lengths, key=lambda key: lengths[key], default=None),
        )

    def cut(self, leg: Leg) -> np.ndarray:
        """The points of the used part of an arc in metres, in the order of travel."""
        length = self.graph.pieces[leg.arc >> 1].length_m
        first, last = leg.from_m / length, leg.to_m / length
        if leg.arc & 1:
            first, last = 1 - last, 1 - first
        line = self.graph.lines[leg.arc >> 1]
        part = shapely.ops.substring(line, first, last, normalized=True)
        points = shapely.get_coordinates(part)
        return points[::-1] if leg.arc & 1 else points

    def draw(self, legs: Sequence[Leg]) -> list[tuple[float, float]]:
        points = np.concatenate([self.cut(leg) for leg in legs])
        rounded = self.graph.projection.to_degrees(points).round(6).tolist()
        places = [(x, y) for x, y in rounded]
        line = [p for i, p in enumerate(places) if i == 0 or p != places[i - 1]]
        # A line needs two points, also if start and destination are the same place.
        return line if len(line) > 1 else line * 2
