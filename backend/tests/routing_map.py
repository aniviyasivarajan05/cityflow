"""Builds small road graphs with positions in metres."""

import numpy as np
import shapely
from app.routing.graph import (
    NetworkData,
    PointData,
    Projection,
    RestrictionData,
    RoadGraph,
    SegmentData,
    Snap,
    build_graph,
)
from app.routing.search import Path, search
from app.routing.weights import (
    Objective,
    Weights,
    build_weights,
    get_stored_speeds,
)

LONGITUDE, LATITUDE = 76.2144, 10.5276
PROJECTION = Projection(LONGITUDE, LATITUDE)


def locate(x: float, y: float) -> tuple[float, float]:
    longitude, latitude = PROJECTION.to_degrees(np.array([x, y]))
    return float(longitude), float(latitude)


class RoutingMap:
    def __init__(self, **places: tuple[float, float]) -> None:
        self.places = places
        self.numbers = {name: number for number, name in enumerate(places, 1)}
        self.segments: list[SegmentData] = []
        self.points: list[PointData] = []
        self.restrictions: list[RestrictionData] = []

    def road(
        self,
        id: int,
        start: str,
        end: str,
        *,
        speed: float = 36,
        oneway: bool = False,
        name: str | None = None,
        roundabout: bool = False,
        assumed: bool = False,
    ) -> None:
        line = shapely.LineString([self.places[start], self.places[end]])
        self.segments.append(
            SegmentData(
                id=id,
                osm_way_id=id,
                start=self.numbers[start],
                end=self.numbers[end],
                name=name,
                ref=None,
                road_class="residential",
                oneway=oneway,
                roundabout=roundabout,
                speed_kmh=speed,
                speed_assumed=assumed,
                length_m=line.length,
                path=shapely.transform(line, PROJECTION.to_degrees),
            )
        )

    def gate(
        self,
        access: str,
        *,
        at: str | None = None,
        segment: int | None = None,
        position: tuple[float, float] = (0, 0),
    ) -> None:
        """Place a gate at a junction, or at a position within a segment."""
        longitude, latitude = locate(*(self.places[at] if at else position))
        self.points.append(
            PointData(
                kind="gate",
                access=access,
                junction_id=self.numbers[at] if at else None,
                segment_id=segment,
                longitude=longitude,
                latitude=latitude,
            )
        )

    def restrict(self, kind: str, start: int, via: str, end: int) -> None:
        self.restrictions.append(RestrictionData(kind, self.numbers[via], start, end))

    def build(self) -> RoadGraph:
        return build_graph(
            NetworkData(
                longitude=LONGITUDE,
                latitude=LATITUDE,
                segments=self.segments,
                points=self.points,
                restrictions=self.restrictions,
            )
        )


def snap(graph: RoadGraph, x: float, y: float) -> Snap:
    return graph.snap(*locate(x, y))


def get_weights(graph: RoadGraph, objective: Objective = "shortest") -> Weights:
    return build_weights(graph, get_stored_speeds(graph), objective)


def find(
    graph: RoadGraph,
    start: tuple[float, float],
    destination: tuple[float, float],
    weights: Weights | None = None,
) -> Path | None:
    """Search with both algorithms, which have to agree."""
    weights = weights or get_weights(graph)
    ends = snap(graph, *start), snap(graph, *destination)
    paths = [search(graph, weights, *ends, estimate=e).path for e in (True, False)]
    costs = [path.cost if path else None for path in paths]
    if costs[0] is None or costs[1] is None:
        assert costs == [None, None]
    else:
        assert abs(costs[0] - costs[1]) < 1e-6
    return paths[0]


def get_roads(graph: RoadGraph, path: Path | None) -> list[int]:
    assert path is not None
    return list(dict.fromkeys(graph.get_segment(leg.arc).id for leg in path.legs))
